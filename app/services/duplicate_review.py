"""Human decisions about possible duplicate incidents: merge, keep apart, undo, split.

A merge moves the reports of one incident (the *source*) onto another (the
*target*) and dismisses the source. Nothing is deleted: the audit row of the
merge keeps what is needed to put it back. A split undoes an automatic merge: the
pipeline attached a report to an incident and staff decide it is a different problem,
so it moves to a new incident of its own. Callers commit.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from geoalchemy2.shape import to_shape
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.core_models import AuditLog, IncidentObservation, PublicVisibilityDecision
from app.domain.enums import FusionDecision, IncidentStatus, PublicVisibilityState
from app.domain.models import Incident, IncidentEvent, Observation
from app.security.rbac import Permission, Principal
from app.services.report_pipeline import MERGE_REVIEW, lock_municipality

MERGED = "MERGED"
HUMAN_MERGE_VERSION = "human-merge-v1"
HUMAN_SPLIT_VERSION = "human-split-v1"

#: A source further along than this has response work that a merge would drop.
_MERGEABLE_SOURCE = frozenset(
    {
        IncidentStatus.DETECTED,
        IncidentStatus.UNVERIFIED,
        IncidentStatus.VERIFIED,
        IncidentStatus.REOPENED,
    }
)
_CLOSED = frozenset({IncidentStatus.RESOLVED, IncidentStatus.DISMISSED})
_HIDDEN = frozenset({PublicVisibilityState.PRIVATE_REVIEW, PublicVisibilityState.SUPPRESSED})


class ReviewError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


async def list_possible_duplicates(
    session: AsyncSession, principal: Principal
) -> list[dict[str, Any]]:
    """Incidents the pipeline flagged, with the incidents each might duplicate."""
    municipality_id = _municipality(principal)
    result = await session.execute(
        select(Incident)
        .where(
            Incident.municipality_id == municipality_id,
            Incident.operational_status == MERGE_REVIEW,
            Incident.status.not_in(_CLOSED),
        )
        .order_by(Incident.created_at)
    )
    items = []
    for incident in result.scalars().all():
        candidates = []
        for candidate_id, detail in (await _candidates(session, incident)).items():
            other = await session.get(Incident, candidate_id)
            if other is not None and other.status not in _CLOSED:
                candidates.append({**_summary(other), **detail})
        items.append({**_summary(incident), "candidates": candidates})
    _audit(
        session,
        principal,
        action="incident.duplicates.list",
        resource_type="municipality",
        resource_id=str(municipality_id),
        new={"incident_ids": [item["id"] for item in items]},
    )
    return items


async def merge_incidents(
    session: AsyncSession,
    principal: Principal,
    *,
    source_id: uuid.UUID,
    target_id: uuid.UUID,
    reason: str,
) -> dict[str, Any]:
    if source_id == target_id:
        raise ReviewError(422, "An incident cannot be merged into itself")
    await lock_municipality(session, _municipality(principal))
    source = await _locked_incident(session, principal, source_id)
    target = await _locked_incident(session, principal, target_id)
    if source.status not in _MERGEABLE_SOURCE:
        raise ReviewError(
            409, f"Cannot merge away a {source.status.value} incident; merge the other way round"
        )
    if target.status in _CLOSED:
        raise ReviewError(409, f"Cannot merge into a {target.status.value} incident")
    if source.public_visibility_status is PublicVisibilityState.SUPPRESSED:
        raise ReviewError(409, "A suppressed incident cannot be merged")
    _require_publisher_if_public(principal, source.public_visibility_status)

    observations = await _observations_of(session, source.id)
    links = list(
        await session.scalars(
            select(IncidentObservation).where(IncidentObservation.incident_id == source.id)
        )
    )
    target_candidates = await _candidates(session, target)
    merge_id = uuid.uuid4()
    snapshot = {
        "source_id": str(source.id),
        "target_id": str(target.id),
        "source": {
            "status": source.status.value,
            "operational_status": source.operational_status,
            "visibility": source.public_visibility_status.value,
            "observation_count": source.observation_count,
        },
        "target": {
            "operational_status": target.operational_status,
            "road_segment_id": str(target.road_segment_id) if target.road_segment_id else None,
            "observation_ids": [str(o.id) for o in await _observations_of(session, target.id)],
        },
        "observation_ids": [str(o.id) for o in observations],
        "links": [
            {
                "observation_id": str(link.observation_id),
                "fusion_decision": link.fusion_decision.value,
                "fusion_score": link.fusion_score,
                "score_version": link.score_version,
                "explanation": link.explanation,
                "linked_by_user_id": (
                    str(link.linked_by_user_id) if link.linked_by_user_id else None
                ),
                "created_at": link.created_at.isoformat(),
            }
            for link in links
        ],
    }

    for observation in observations:
        observation.incident_id = target.id
    for link in links:
        session.add(
            IncidentObservation(
                incident_id=target.id,
                observation_id=link.observation_id,
                fusion_decision=FusionDecision.SAME_INCIDENT,
                fusion_score=link.fusion_score,
                score_version=HUMAN_MERGE_VERSION,
                explanation={**link.explanation, "merge_id": str(merge_id)},
                linked_by_user_id=principal.user_id,
                created_at=link.created_at,
            )
        )
        await session.delete(link)

    target.observation_count += source.observation_count
    target.road_segment_id = target.road_segment_id or source.road_segment_id
    _widen_seen_window(target, observations)
    if target.operational_status == MERGE_REVIEW and source.id in target_candidates:
        target.operational_status = None

    previous = source.status
    source.status = IncidentStatus.DISMISSED
    source.operational_status = MERGED
    source.observation_count = 0
    if source.public_visibility_status not in _HIDDEN:
        _set_visibility(
            session, principal, source, PublicVisibilityState.PRIVATE_REVIEW, "MERGED", reason
        )

    _event(
        session,
        principal,
        source,
        "merged_into",
        reason,
        previous=previous,
        merge_id=merge_id,
        target_incident_id=str(target.id),
    )
    _event(
        session,
        principal,
        target,
        "merge_received",
        reason,
        previous=target.status,
        merge_id=merge_id,
        source_incident_id=str(source.id),
    )
    _audit(
        session,
        principal,
        action="incident.merge",
        resource_type="incident_merge",
        resource_id=str(merge_id),
        previous=snapshot,
        new={"source_id": str(source.id), "target_id": str(target.id)},
        reason=reason,
        entry_id=merge_id,
    )
    await session.flush()
    return {
        "merge_id": str(merge_id),
        "source_incident_id": str(source.id),
        "target_incident_id": str(target.id),
        "observations_moved": len(observations),
    }


async def undo_merge(
    session: AsyncSession, principal: Principal, *, merge_id: uuid.UUID, reason: str
) -> dict[str, Any]:
    municipality_id = _municipality(principal)
    await lock_municipality(session, municipality_id)
    entry = await session.get(AuditLog, merge_id)
    if (
        entry is None
        or entry.action != "incident.merge"
        or entry.municipality_id != municipality_id
    ):
        raise ReviewError(404, "Merge not found")
    undone = await session.scalar(
        select(AuditLog.id).where(
            AuditLog.action == "incident.merge_undo", AuditLog.resource_id == str(merge_id)
        )
    )
    if undone is not None:
        raise ReviewError(409, "This merge has already been undone")

    snapshot = entry.previous_value
    source = await _locked_incident(session, principal, uuid.UUID(snapshot["source_id"]))
    target = await _locked_incident(session, principal, uuid.UUID(snapshot["target_id"]))
    moved_ids = [uuid.UUID(value) for value in snapshot["observation_ids"]]
    observations = list(
        await session.scalars(select(Observation).where(Observation.id.in_(moved_ids)))
    )
    if source.operational_status != MERGED or any(
        observation.incident_id != target.id for observation in observations
    ):
        raise ReviewError(409, "These incidents changed since the merge; undo later merges first")
    before = snapshot["source"]
    visibility = PublicVisibilityState(before["visibility"])
    _require_publisher_if_public(principal, visibility)

    for observation in observations:
        observation.incident_id = source.id
    for saved in snapshot["links"]:
        observation_id = uuid.UUID(saved["observation_id"])
        current = await session.get(IncidentObservation, (target.id, observation_id))
        if current is not None:
            await session.delete(current)
        linked_by = saved["linked_by_user_id"]
        session.add(
            IncidentObservation(
                incident_id=source.id,
                observation_id=observation_id,
                fusion_decision=FusionDecision(saved["fusion_decision"]),
                fusion_score=saved["fusion_score"],
                score_version=saved["score_version"],
                explanation=saved["explanation"],
                linked_by_user_id=uuid.UUID(linked_by) if linked_by else None,
                created_at=datetime.fromisoformat(saved["created_at"]),
            )
        )
    await session.flush()

    previous = source.status
    source.status = IncidentStatus(before["status"])
    source.operational_status = before["operational_status"]
    source.observation_count = before["observation_count"]
    if (
        visibility not in _HIDDEN
        and source.public_visibility_status is PublicVisibilityState.PRIVATE_REVIEW
    ):
        _set_visibility(session, principal, source, visibility, "MERGE_UNDONE", reason)

    target.observation_count -= before["observation_count"]
    if snapshot["target"]["road_segment_id"] is None:
        target.road_segment_id = None
    if snapshot["target"]["operational_status"] == MERGE_REVIEW:
        target.operational_status = MERGE_REVIEW
    remaining = await _observations_of(session, target.id)
    if remaining:
        target.first_seen_at = target.last_seen_at = None
        _widen_seen_window(target, remaining)

    original_ids = set(snapshot["target"]["observation_ids"])
    stayed = [str(o.id) for o in remaining if str(o.id) not in original_ids]
    _event(
        session,
        principal,
        source,
        "merge_undone",
        reason,
        previous=previous,
        merge_id=merge_id,
        target_incident_id=str(target.id),
    )
    _event(
        session,
        principal,
        target,
        "merge_undone",
        reason,
        previous=target.status,
        merge_id=merge_id,
        source_incident_id=str(source.id),
    )
    _audit(
        session,
        principal,
        action="incident.merge_undo",
        resource_type="incident_merge",
        resource_id=str(merge_id),
        new={"observations_left_on_target": stayed},
        reason=reason,
    )
    await session.flush()
    return {
        "merge_id": str(merge_id),
        "source_incident_id": str(source.id),
        "target_incident_id": str(target.id),
        "observations_restored": len(observations),
        # Reports that arrived after the merge; a person should check them.
        "observations_added_since_merge": stayed,
    }


async def keep_separate(
    session: AsyncSession, principal: Principal, *, incident_id: uuid.UUID, reason: str
) -> dict[str, Any]:
    await lock_municipality(session, _municipality(principal))
    incident = await _locked_incident(session, principal, incident_id)
    if incident.operational_status != MERGE_REVIEW:
        raise ReviewError(409, "This incident is not waiting for a duplicate decision")
    candidate_ids = [str(value) for value in await _candidates(session, incident)]
    incident.operational_status = None
    _event(
        session,
        principal,
        incident,
        "kept_separate",
        reason,
        previous=incident.status,
        candidate_incident_ids=candidate_ids,
    )
    _audit(
        session,
        principal,
        action="incident.keep_separate",
        resource_type="incident",
        resource_id=str(incident.id),
        previous={"operational_status": MERGE_REVIEW},
        new={"candidate_incident_ids": candidate_ids},
        reason=reason,
    )
    await session.flush()
    return {"incident_id": str(incident.id), "decision": "KEPT_SEPARATE"}


async def split_observation(
    session: AsyncSession, principal: Principal, *, observation_id: uuid.UUID, reason: str
) -> dict[str, Any]:
    """Undo an automatic merge: move one report off its incident onto a new incident.

    The incident's report count goes down by one, the new incident starts at one, and
    both get an event; the audit row keeps where the report was. The report must not be
    its incident's only one (there is nothing to split from), and the incident must not
    be closed.
    """
    await lock_municipality(session, _municipality(principal))
    observation = await session.scalar(
        select(Observation).where(Observation.id == observation_id).with_for_update()
    )
    if observation is None or observation.incident_id is None:
        raise ReviewError(404, "Report not found")
    incident = await _locked_incident(session, principal, observation.incident_id)
    if incident.status in _CLOSED:
        raise ReviewError(409, f"Cannot split a report off a {incident.status.value} incident")
    others = [o for o in await _observations_of(session, incident.id) if o.id != observation.id]
    if not others:
        raise ReviewError(409, "This is the incident's only report; there is nothing to split")
    _require_publisher_if_public(principal, incident.public_visibility_status)

    link = await session.get(IncidentObservation, (incident.id, observation.id))
    split = Incident(
        id=uuid.uuid4(),
        municipality_id=incident.municipality_id,
        canonical_category=observation.event_category or incident.canonical_category,
        location=observation.location,
        status=IncidentStatus.UNVERIFIED,
        first_seen_at=observation.observed_at,
        last_seen_at=observation.observed_at,
        observation_count=1,
        road_segment_id=incident.road_segment_id,
    )
    session.add(split)
    await session.flush()
    observation.incident_id = split.id
    previous_link = None
    if link is not None:
        previous_link = {
            "fusion_decision": link.fusion_decision.value,
            "fusion_score": link.fusion_score,
            "score_version": link.score_version,
        }
        session.add(
            IncidentObservation(
                incident_id=split.id,
                observation_id=observation.id,
                fusion_decision=FusionDecision.NEW_INCIDENT,
                fusion_score=link.fusion_score,
                score_version=HUMAN_SPLIT_VERSION,
                explanation={**link.explanation, "split_from": str(incident.id)},
                linked_by_user_id=principal.user_id,
            )
        )
        await session.delete(link)
    incident.observation_count = max(1, incident.observation_count - 1)
    incident.first_seen_at = incident.last_seen_at = None
    _widen_seen_window(incident, others)

    _event(
        session,
        principal,
        incident,
        "report_split_off",
        reason,
        previous=incident.status,
        observation_id=str(observation.id),
        new_incident_id=str(split.id),
    )
    _event(
        session,
        principal,
        split,
        "split_from",
        reason,
        previous=split.status,
        observation_id=str(observation.id),
        source_incident_id=str(incident.id),
    )
    _audit(
        session,
        principal,
        action="incident.split",
        resource_type="observation",
        resource_id=str(observation.id),
        previous={"incident_id": str(incident.id), "link": previous_link},
        new={"incident_id": str(split.id)},
        reason=reason,
    )
    await session.flush()
    return {
        "observation_id": str(observation.id),
        "from_incident_id": str(incident.id),
        "new_incident_id": str(split.id),
        "from_report_count": incident.observation_count,
    }


def _municipality(principal: Principal) -> uuid.UUID:
    if principal.municipality_id is None:
        raise ReviewError(422, "A municipality context is required")
    return principal.municipality_id


def _require_publisher_if_public(principal: Principal, state: PublicVisibilityState) -> None:
    if state not in _HIDDEN and not principal.can(Permission.PUBLISH_INCIDENT):
        raise ReviewError(403, "Merging or restoring a public incident needs publish permission")


async def _locked_incident(
    session: AsyncSession, principal: Principal, incident_id: uuid.UUID
) -> Incident:
    incident = await session.scalar(
        select(Incident)
        .where(Incident.id == incident_id, Incident.municipality_id == _municipality(principal))
        .with_for_update()
    )
    if incident is None:
        raise ReviewError(404, "Incident not found")
    return incident


async def _observations_of(session: AsyncSession, incident_id: uuid.UUID) -> list[Observation]:
    return list(
        await session.scalars(select(Observation).where(Observation.incident_id == incident_id))
    )


async def _candidates(session: AsyncSession, incident: Incident) -> dict[uuid.UUID, dict[str, Any]]:
    """What the pipeline thought ``incident`` might duplicate, following later merges."""
    links = await session.scalars(
        select(IncidentObservation).where(
            IncidentObservation.incident_id == incident.id,
            IncidentObservation.fusion_decision == FusionDecision.POSSIBLE_MATCH,
        )
    )
    found: dict[uuid.UUID, dict[str, Any]] = {}
    for link in links:
        for candidate in link.explanation.get("candidates", []):
            if candidate["decision"] == FusionDecision.NEW_INCIDENT.value:
                continue
            candidate_id = await _current_incident(session, uuid.UUID(candidate["incident_id"]))
            if candidate_id != incident.id:
                found[candidate_id] = {
                    "score": candidate["score"],
                    "reasons": candidate["reasons"],
                    "distance_m": candidate["factors"]["distance_m"],
                    # Absent on rows written before fusion-rules-v3.
                    "signal_count": candidate["factors"].get("signal_count"),
                }
    return found


async def _current_incident(session: AsyncSession, incident_id: uuid.UUID) -> uuid.UUID:
    """The incident that now holds ``incident_id``'s reports."""
    seen: set[uuid.UUID] = set()
    while incident_id not in seen:
        seen.add(incident_id)
        incident = await session.get(Incident, incident_id)
        if incident is None or incident.operational_status != MERGED:
            break
        event = await session.scalar(
            select(IncidentEvent)
            .where(
                IncidentEvent.incident_id == incident_id,
                IncidentEvent.event_type == "merged_into",
            )
            .order_by(IncidentEvent.timestamp.desc())
            .limit(1)
        )
        if event is None:
            break
        incident_id = uuid.UUID(event.event_metadata["target_incident_id"])
    return incident_id


def _widen_seen_window(incident: Incident, observations: list[Observation]) -> None:
    times = [o.observed_at for o in observations if o.observed_at is not None]
    times += [t for t in (incident.first_seen_at, incident.last_seen_at) if t is not None]
    if times:
        incident.first_seen_at, incident.last_seen_at = min(times), max(times)


def _summary(incident: Incident) -> dict[str, Any]:
    point = to_shape(incident.location) if incident.location is not None else None
    return {
        "id": str(incident.id),
        "category": incident.canonical_category.value,
        "status": incident.status.value,
        "latitude": point.y if point else None,
        "longitude": point.x if point else None,
        "observation_count": incident.observation_count,
        "first_seen_at": incident.first_seen_at,
        "last_seen_at": incident.last_seen_at,
    }


def _set_visibility(
    session: AsyncSession,
    principal: Principal,
    incident: Incident,
    state: PublicVisibilityState,
    reason_code: str,
    explanation: str,
) -> None:
    incident.public_visibility_status = state
    session.add(
        PublicVisibilityDecision(
            incident_id=incident.id,
            state=state,
            reviewer_id=principal.user_id,
            reason_code=reason_code,
            explanation=explanation,
        )
    )


def _event(
    session: AsyncSession,
    principal: Principal,
    incident: Incident,
    event_type: str,
    reason: str,
    *,
    previous: IncidentStatus,
    merge_id: uuid.UUID | None = None,
    **metadata: Any,
) -> None:
    if merge_id is not None:
        metadata["merge_id"] = str(merge_id)
    session.add(
        IncidentEvent(
            incident_id=incident.id,
            event_type=event_type,
            previous_state=previous.value,
            new_state=incident.status.value,
            actor=str(principal.user_id),
            actor_user_id=principal.user_id,
            explanation=reason,
            event_metadata=metadata,
        )
    )


def _audit(
    session: AsyncSession,
    principal: Principal,
    *,
    action: str,
    resource_type: str,
    resource_id: str,
    previous: dict[str, Any] | None = None,
    new: dict[str, Any] | None = None,
    reason: str | None = None,
    entry_id: uuid.UUID | None = None,
) -> None:
    session.add(
        AuditLog(
            id=entry_id or uuid.uuid4(),
            actor_user_id=principal.user_id,
            municipality_id=principal.municipality_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            previous_value=previous,
            new_value=new,
            reason=reason,
        )
    )


__all__ = [
    "MERGED",
    "split_observation",
    "ReviewError",
    "keep_separate",
    "list_possible_duplicates",
    "merge_incidents",
    "undo_merge",
]
