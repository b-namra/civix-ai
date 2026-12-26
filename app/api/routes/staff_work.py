"""Staff work: the queue, the dashboard, the inspector and rejecting a report.

* ``GET /staff/queue``: incidents to work on, with filters, sorting, service-target
  state and a total.
* ``GET /staff/dashboard``: the command centre's summary numbers.
* ``GET /incidents/{id}/inspector``: one incident with its reports, photos, what the
  photo AI said, how the reports were grouped, and possible duplicates.
* ``POST /incidents/{id}/reject``: close it without action, with a reason the
  reporters are told.

Staff see their own municipality; an administrator with none sees all.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, time, timedelta
from enum import StrEnum
from statistics import median
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from geoalchemy2.shape import to_shape
from pydantic import BaseModel, Field
from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.account import report_updates
from app.api.incident_access import load_incident
from app.boundaries.incident_wards import wards_of
from app.domain.core_models import (
    AIAnalysis,
    IncidentObservation,
    MediaAsset,
    Municipality,
    ObservationMedia,
    Ward,
)
from app.domain.enums import FusionDecision, IncidentStatus, PublicVisibilityState
from app.domain.models import Incident, IncidentEvent, Observation
from app.domain.report_categories import REPORT_CATEGORY, incident_category, report_category
from app.infrastructure.config import settings
from app.infrastructure.database import get_db
from app.infrastructure.media_links import signed_download
from app.photoai.detector import load_detector
from app.photoai.jobs import photo_ai_view
from app.photoai.models import PhotoAssessment
from app.photocapture.capture import full_view as capture_view
from app.photocapture.capture import wards_by_id
from app.security import ward_scope
from app.security.auth import get_principal, require_permission
from app.security.rbac import Permission, Principal
from app.services import duplicate_review, lifecycle
from app.services.report_pipeline import MERGE_REVIEW
from app.services.workflows import enqueue_domain_event
from app.staff import sla
from app.triage.suggest import queue_priority, queue_severity
from app.triage.suggest import staff_view as triage_view

router = APIRouter(tags=["staff-work"])

KATHMANDU = ZoneInfo("Asia/Kathmandu")
QUEUE_SCAN_LIMIT = 2000
viewer = require_permission(Permission.VIEW_INTERNAL_OBSERVATIONS)


class Sort(StrEnum):
    PRIORITY = "priority"
    SEVERITY = "severity"
    DUE = "due"
    OLDEST = "oldest"
    NEWEST = "newest"
    REPORTS = "reports"


def _scoped(query: Select[Any], principal: Principal) -> Select[Any]:
    if principal.municipality_id is not None:
        query = query.where(Incident.municipality_id == principal.municipality_id)
    scoped: Select[Any] = ward_scope.scoped(query, principal)
    return scoped


async def _tables(
    session: AsyncSession, municipality_ids: set[uuid.UUID]
) -> dict[uuid.UUID, dict[str, dict[str, float]]]:
    if not municipality_ids:
        return {}
    rows = await session.execute(
        select(Municipality.id, Municipality.configuration).where(
            Municipality.id.in_(municipality_ids)
        )
    )
    return {mid: sla.targets(config) for mid, config in rows.all()}


async def _assigned_due(
    session: AsyncSession, incident_ids: list[uuid.UUID]
) -> dict[uuid.UUID, datetime]:
    """The due time from each incident's latest assignment."""
    if not incident_ids:
        return {}
    rows = await session.execute(
        select(IncidentEvent.incident_id, IncidentEvent.event_metadata)
        .where(
            IncidentEvent.incident_id.in_(incident_ids),
            IncidentEvent.event_type == "incident_assigned",
        )
        .distinct(IncidentEvent.incident_id)
        .order_by(IncidentEvent.incident_id, IncidentEvent.timestamp.desc())
    )
    found = {}
    for incident_id, metadata in rows.all():
        due = sla.parse_due(metadata)
        if due is not None:
            found[incident_id] = due
    return found


async def _slas(
    session: AsyncSession, incidents: list[Incident], now: datetime
) -> dict[uuid.UUID, sla.Sla]:
    tables = await _tables(session, {i.municipality_id for i in incidents if i.municipality_id})
    due = await _assigned_due(session, [i.id for i in incidents])
    default = sla.targets(None)
    return {
        i.id: sla.evaluate(
            i,
            tables.get(i.municipality_id, default) if i.municipality_id else default,
            now,
            due.get(i.id),
        )
        for i in incidents
    }


def _needs_review(incident: Incident) -> bool:
    return incident.status in sla.NEEDS_REVIEW or incident.operational_status == MERGE_REVIEW


def _point(incident: Incident) -> tuple[float | None, float | None]:
    stored: Any = incident.location
    if stored is None:
        return None, None
    shape = to_shape(stored)
    return shape.y, shape.x


def _summary(incident: Incident, wards: dict[uuid.UUID, Ward], state: sla.Sla) -> dict[str, Any]:
    lat, lon = _point(incident)
    ward = wards.get(incident.id)
    return {
        "id": str(incident.id),
        "category": incident.canonical_category.value,
        "report_category": report_category(incident.canonical_category),
        "subtype": incident.subtype,
        "status": incident.status.value,
        "operational_status": incident.operational_status,
        "needs_review": _needs_review(incident),
        "severity": incident.severity_score,
        "priority": incident.priority_score,
        "confidence": incident.confidence,
        "report_count": incident.observation_count,
        "first_seen_at": incident.first_seen_at,
        "last_seen_at": incident.last_seen_at,
        "latitude": lat,
        "longitude": lon,
        "ward": (
            {
                "code": ward.code,
                "name": ward.name,
                # NEAREST: in a gap between ward outlines, the nearest ward within 300 m.
                "assigned": (
                    incident.ward_assignment if incident.ward_id == ward.id else "IN_WARD"
                ),
            }
            if ward
            else None
        ),
        "team": incident.assigned_entity,
        "office": incident.assigned_authority,
        "public_state": incident.public_visibility_status.value,
        # Severity and priority for sorting: the staff value, else suggested by rules,
        # with the reasons for "Why this priority?". Only the queue's order uses it.
        "triage": triage_view(incident),
        "sla": state.view(),
    }


async def _wards(session: AsyncSession, incidents: list[Incident]) -> dict[uuid.UUID, Ward]:
    """Incident id -> its ward (saved, or by where it is)."""
    return await wards_of(session, (i.id for i in incidents))


def _parse_categories(values: list[str] | None) -> list[str] | None:
    if not values:
        return None
    found = []
    for value in values:
        kind = report_category(incident_category(value))
        if kind is None:
            raise HTTPException(status_code=422, detail=f"Unknown category: {value}")
        found.append(str(kind))
    return found


@router.get("/staff/queue")
async def queue(
    status: list[IncidentStatus] | None = Query(default=None),
    category: list[str] | None = Query(default=None, description="Report or incident category"),
    ward: str | None = Query(default=None, max_length=64, description="Ward code"),
    office: str | None = Query(default=None, max_length=255),
    team: str | None = Query(default=None, max_length=255),
    overdue: bool | None = None,
    needs_review: bool | None = None,
    sort: Sort = Sort.PRIORITY,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(viewer),
) -> dict[str, Any]:
    now = datetime.now(UTC)
    wanted = status or sorted(sla.OPEN)
    query = _scoped(select(Incident), principal).where(
        Incident.status.in_(wanted),
        or_(Incident.operational_status.is_(None), Incident.operational_status != "MERGED"),
    )
    kinds = _parse_categories(category)
    if kinds is not None:
        stored = [c for c, r in _all_categories().items() if r in kinds]
        query = query.where(Incident.canonical_category.in_(stored))
    if office:
        query = query.where(Incident.assigned_authority == office)
    if team:
        query = query.where(Incident.assigned_entity == team)
    if ward:
        ward_query = select(Ward).where(Ward.code == ward)
        if principal.municipality_id is not None:
            ward_query = ward_query.where(Ward.municipality_id == principal.municipality_id)
        place = (await session.scalars(ward_query)).first()
        if place is None:
            raise HTTPException(status_code=404, detail="Unknown ward")
        ward_scope.require_ward(principal, place)
        query = query.where(
            or_(
                Incident.ward_id == place.id,
                Incident.ward_id.is_(None) & func.ST_Contains(place.geometry, Incident.location),
            )
        )
    if needs_review is not None:
        review = or_(
            Incident.status.in_(sorted(sla.NEEDS_REVIEW)),
            Incident.operational_status == MERGE_REVIEW,
        )
        query = query.where(review if needs_review else ~review)
    rows = list((await session.scalars(query.limit(QUEUE_SCAN_LIMIT))).all())
    states = await _slas(session, rows, now)
    if overdue is not None:
        rows = [r for r in rows if (states[r.id].state == "OVERDUE") == overdue]
    rows.sort(key=_sort_key(sort, states, now))
    page = rows[offset : offset + limit]
    wards = await _wards(session, page)
    return {
        "total": len(rows),
        "truncated": len(rows) >= QUEUE_SCAN_LIMIT,
        "items": [_summary(r, wards, states[r.id]) for r in page],
        "sla_note": "Service targets are starting values, not calibrated.",
    }


def _all_categories() -> dict[Any, str]:
    return {incident: str(kind) for incident, kind in REPORT_CATEGORY.items()}


def _sort_key(sort: Sort, states: dict[uuid.UUID, sla.Sla], now: datetime) -> Any:
    far = now + timedelta(days=3650)
    old = datetime(1970, 1, 1, tzinfo=UTC)

    def key(incident: Incident) -> Any:
        seen = incident.first_seen_at or incident.created_at or now
        # Staff values first, else the rules' suggestion; "Not scored yet" sorts last.
        if sort is Sort.PRIORITY:
            value = queue_priority(incident)
            return (value is None, -(value or 0.0), seen)
        if sort is Sort.SEVERITY:
            value = queue_severity(incident)
            return (value is None, -(value or 0.0), seen)
        if sort is Sort.DUE:
            return (states[incident.id].due_at or far, seen)
        if sort is Sort.OLDEST:
            return (seen,)
        if sort is Sort.NEWEST:
            return (-(seen - old).total_seconds(),)
        return (-incident.observation_count, seen)

    return key


@router.get("/staff/dashboard")
async def dashboard(
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(viewer),
) -> dict[str, Any]:
    now = datetime.now(UTC)
    local_end = datetime.combine(now.astimezone(KATHMANDU).date(), time.max, tzinfo=KATHMANDU)
    open_rows = list(
        (
            await session.scalars(
                _scoped(select(Incident), principal).where(
                    Incident.status.in_(sorted(sla.OPEN)),
                    or_(
                        Incident.operational_status.is_(None),
                        Incident.operational_status != "MERGED",
                    ),
                )
            )
        ).all()
    )
    states = await _slas(session, open_rows, now)
    by_status: dict[str, int] = {}
    for row in open_rows:
        by_status[row.status.value] = by_status.get(row.status.value, 0) + 1
    since = now - timedelta(days=30)
    resolved = list(
        (
            await session.scalars(
                _scoped(select(Incident), principal).where(
                    Incident.status == IncidentStatus.RESOLVED, Incident.resolved_at >= since
                )
            )
        ).all()
    )
    resolved_states = await _slas(session, resolved, now)
    fix_hours = [
        (r.resolved_at - (r.first_seen_at or r.created_at)).total_seconds() / 3600
        for r in resolved
        if r.resolved_at and (r.first_seen_at or r.created_at)
    ]
    verified = await session.execute(
        _scoped(
            select(Incident.first_seen_at, func.min(IncidentEvent.timestamp))
            .join(IncidentEvent, IncidentEvent.incident_id == Incident.id)
            .where(
                IncidentEvent.event_type == "human_review",
                IncidentEvent.new_state == IncidentStatus.VERIFIED.value,
                IncidentEvent.timestamp >= since,
            )
            .group_by(Incident.id, Incident.first_seen_at),
            principal,
        )
    )
    verify_hours = [
        (at - seen).total_seconds() / 3600 for seen, at in verified.all() if seen and at
    ]
    new_24h = await session.scalar(
        _scoped(select(func.count()).select_from(Incident), principal).where(
            Incident.created_at >= now - timedelta(hours=24)
        )
    )
    return {
        "generated_at": now,
        "open_total": len(open_rows),
        "open_by_status": by_status,
        "needs_review": sum(1 for r in open_rows if _needs_review(r)),
        "overdue": sum(1 for s in states.values() if s.state == "OVERDUE"),
        "due_soon": sum(1 for s in states.values() if s.state == "DUE_SOON"),
        "due_today": sum(1 for s in states.values() if s.due_at and now <= s.due_at <= local_end),
        "new_24h": int(new_24h or 0),
        "last_30_days": {
            "resolved": len(resolved),
            "sla_met": sum(1 for s in resolved_states.values() if s.state == "MET"),
            "sla_missed": sum(1 for s in resolved_states.values() if s.state == "MISSED"),
            "hours_to_verify": _spread(verify_hours),
            "hours_to_resolve": _spread(fix_hours),
        },
        "sla_note": "Service targets are starting values, not calibrated.",
    }


def _spread(values: list[float]) -> dict[str, float | int | None]:
    if not values:
        return {"count": 0, "mean": None, "median": None}
    return {
        "count": len(values),
        "mean": round(sum(values) / len(values), 1),
        "median": round(median(values), 1),
    }


@router.get("/incidents/{incident_id}/inspector")
async def inspector(
    incident_id: str,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(viewer),
) -> dict[str, Any]:
    incident = await load_incident(session, incident_id, principal)
    now = datetime.now(UTC)
    state = (await _slas(session, [incident], now))[incident.id]
    links = list(
        (
            await session.execute(
                select(IncidentObservation, Observation)
                .join(Observation, Observation.id == IncidentObservation.observation_id)
                .where(IncidentObservation.incident_id == incident.id)
                .order_by(Observation.received_at.nullslast(), Observation.created_at)
            )
        ).all()
    )
    ids = [observation.id for _, observation in links]
    media = (
        await session.execute(
            select(ObservationMedia, MediaAsset)
            .join(MediaAsset, MediaAsset.id == ObservationMedia.media_asset_id)
            .where(ObservationMedia.observation_id.in_(ids))
            .order_by(ObservationMedia.position)
        )
    ).all()
    photos: dict[uuid.UUID, list[dict[str, Any]]] = {}
    show_photos = principal.can(Permission.VIEW_SENSITIVE_EVIDENCE)
    capture_wards = await wards_by_id(session, [link.capture_ward_id for link, _ in media])
    for link, asset in media:
        url = None
        if show_photos:
            url, _ = signed_download(asset.storage_key, settings.after_photo_url_seconds)
        photos.setdefault(link.observation_id, []).append(
            {
                "media_asset_id": str(asset.id),
                "url": url,
                "mime_type": asset.mime_type,
                "shown_publicly": asset.shown_publicly,
                "position": link.position,
                "capture": capture_view(link, capture_wards),
            }
        )
    assessments: dict[uuid.UUID, list[PhotoAssessment]] = {}
    for row in await session.scalars(
        select(PhotoAssessment).where(PhotoAssessment.observation_id.in_(ids))
    ):
        assessments.setdefault(row.observation_id, []).append(row)
    analyses: dict[uuid.UUID, list[AIAnalysis]] = {}
    for analysis in await session.scalars(
        select(AIAnalysis).where(AIAnalysis.observation_id.in_(ids))
    ):
        analyses.setdefault(analysis.observation_id, []).append(analysis)
    off_reason = load_detector().reason

    reports = []
    for link, observation in links:
        ai = [
            {
                "predicted_category": report_category(a.predicted_class),
                "confidence": a.confidence,
                "visual_severity": a.visual_severity,
                "detections": (a.detections or [])[:10],
                "model_version": a.model_version,
                "evidence_kind": a.evidence_kind.value,
            }
            for a in analyses.get(observation.id, [])
        ]
        reports.append(
            {
                "observation_id": str(observation.id),
                "received_at": observation.received_at or observation.created_at,
                "via": (observation.provenance or {}).get("via", "REPORT"),
                "source_type": observation.source_type.value,
                "reported_category": report_category(observation.submitter_category),
                "description": observation.description,
                "photos": photos.get(observation.id, []),
                "photo_ai": photo_ai_view(
                    len(photos.get(observation.id, [])),
                    assessments.get(observation.id, []),
                    off_reason,
                    [p["media_asset_id"] for p in photos.get(observation.id, [])],
                ),
                "ai_analysis": ai,
                "grouping": {
                    "decision": link.fusion_decision.value,
                    "score": link.fusion_score,
                    "reasons": (link.explanation or {}).get("reasons", []),
                    "linked_by_staff": link.linked_by_user_id is not None,
                },
            }
        )
    all_ai = [a for rows in analyses.values() for a in rows if a.predicted_class is not None]
    best = max(all_ai, key=lambda a: a.confidence or 0.0, default=None)
    predicted = report_category(best.predicted_class) if best else None
    candidates = await duplicate_review._candidates(session, incident)
    wards = await _wards(session, [incident])
    return {
        "incident": _summary(incident, wards, state),
        "ai": {
            "predicted_category": predicted,
            "confidence": best.confidence if best else None,
            "agrees_with_category": (
                None
                if predicted is None
                else predicted == report_category(incident.canonical_category)
            ),
            "visual_severity": incident.visual_severity,
            "analyses": len(all_ai),
            "photo_ai_off_reason": off_reason,
        },
        "reports": reports,
        "photos_shown": show_photos,
        "duplicate_candidates": [
            {"incident_id": str(other), **details} for other, details in candidates.items()
        ],
        "pending_merge_review": incident.operational_status == MERGE_REVIEW
        or any(link.fusion_decision is FusionDecision.POSSIBLE_MATCH for link, _ in links),
    }


# ------------------------------------------------------------------- public photos


class PhotoVisibility(BaseModel):
    public: bool
    reason: str | None = Field(default=None, max_length=500)


@router.post("/incidents/{incident_id}/photos/{media_asset_id}/visibility")
async def set_photo_visibility(
    incident_id: str,
    media_asset_id: uuid.UUID,
    payload: PhotoVisibility,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    """Show one report photo publicly, or stop showing it. Check it for faces and plates first."""
    if not principal.can(Permission.VIEW_SENSITIVE_EVIDENCE) or not (
        principal.can(Permission.VERIFY_INCIDENT) or principal.can(Permission.PUBLISH_INCIDENT)
    ):
        raise HTTPException(status_code=403, detail="Not allowed to publish photos")
    incident = await load_incident(session, incident_id, principal)
    asset = await session.scalar(
        select(MediaAsset)
        .join(ObservationMedia, ObservationMedia.media_asset_id == MediaAsset.id)
        .join(
            IncidentObservation,
            IncidentObservation.observation_id == ObservationMedia.observation_id,
        )
        .where(MediaAsset.id == media_asset_id, IncidentObservation.incident_id == incident.id)
    )
    if asset is None:
        raise HTTPException(status_code=404, detail="That photo isn't part of this incident")
    if payload.public and asset.processing_state.startswith("REJECTED"):
        raise HTTPException(status_code=409, detail="A rejected upload can't be shown")
    before = asset.shown_publicly
    asset.shown_publicly = payload.public
    asset.shown_publicly_by = principal.user_id if payload.public else None
    asset.shown_publicly_at = datetime.now(UTC) if payload.public else None
    lifecycle.audit(
        session,
        incident,
        actor_user_id=principal.user_id,
        action="incident.photo.show_publicly" if payload.public else "incident.photo.hide",
        previous={"media_asset_id": str(asset.id), "shown_publicly": before},
        new={"media_asset_id": str(asset.id), "shown_publicly": payload.public},
        reason=payload.reason,
    )
    await session.commit()
    return {"media_asset_id": str(asset.id), "shown_publicly": asset.shown_publicly}


# ------------------------------------------------------------------- reject


class StaffPriority(BaseModel):
    """Staff's own severity and priority (0 to 1). ``null`` clears it, so the queue goes
    back to the rules' suggestion; leaving a field out keeps it as it is."""

    severity: float | None = Field(default=None, ge=0, le=1)
    priority: float | None = Field(default=None, ge=0, le=1)
    reason: str | None = Field(default=None, max_length=500)


@router.put("/incidents/{incident_id}/priority")
async def set_priority(
    incident_id: str,
    payload: StaffPriority,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    """Staff set (or clear) the incident's severity and priority. The rules never
    overwrite a staff value. Severity is the one service targets and alert drafts read,
    as when it is corrected in a review."""
    given = payload.model_fields_set & {"severity", "priority"}
    if not given:
        raise HTTPException(status_code=422, detail="Give severity, priority or both")
    if "severity" in given and not principal.can(Permission.CHANGE_SEVERITY):
        raise HTTPException(status_code=403, detail="Not allowed to change severity")
    if "priority" in given and not (
        principal.can(Permission.CHANGE_SEVERITY) or principal.can(Permission.ASSIGN_INCIDENT)
    ):
        raise HTTPException(status_code=403, detail="Not allowed to change priority")
    incident = await load_incident(session, incident_id, principal)
    previous = {"severity": incident.severity_score, "priority": incident.priority_score}
    if "severity" in given:
        incident.severity_score = payload.severity
    if "priority" in given:
        incident.priority_score = payload.priority
    new = {"severity": incident.severity_score, "priority": incident.priority_score}
    lifecycle.record(
        session,
        incident,
        event_type="priority_set_by_staff",
        previous_state=None,
        new_state=None,
        actor_user_id=principal.user_id,
        explanation=(payload.reason or "").strip() or None,
        metadata={"previous": previous, "new": new},
    )
    lifecycle.audit(
        session,
        incident,
        actor_user_id=principal.user_id,
        action="incident.set_priority",
        previous=previous,
        new=new,
        reason=(payload.reason or "").strip() or None,
    )
    await session.commit()
    return {"id": str(incident.id), "triage": triage_view(incident)}


class RejectReason(StrEnum):
    DUPLICATE = "DUPLICATE"
    NOT_A_PROBLEM = "NOT_A_PROBLEM"
    ALREADY_FIXED = "ALREADY_FIXED"
    OUTSIDE_AREA = "OUTSIDE_AREA"
    NOT_OUR_RESPONSIBILITY = "NOT_OUR_RESPONSIBILITY"
    INSUFFICIENT_INFORMATION = "INSUFFICIENT_INFORMATION"
    ABUSIVE_OR_SPAM = "ABUSIVE_OR_SPAM"
    OTHER = "OTHER"


REASON_TEXT: dict[RejectReason, tuple[str, str]] = {
    RejectReason.DUPLICATE: ("Already reported", "पहिले नै रिपोर्ट गरिएको"),
    RejectReason.NOT_A_PROBLEM: ("Not a problem that needs action", "काम गर्नुपर्ने समस्या होइन"),
    RejectReason.ALREADY_FIXED: ("Already fixed", "पहिले नै मर्मत भइसकेको"),
    RejectReason.OUTSIDE_AREA: ("Outside this municipality", "यो नगरपालिकाभन्दा बाहिर"),
    RejectReason.NOT_OUR_RESPONSIBILITY: (
        "Handled by another authority",
        "अर्को निकायको जिम्मेवारी",
    ),
    RejectReason.INSUFFICIENT_INFORMATION: ("Not enough information", "पर्याप्त जानकारी छैन"),
    RejectReason.ABUSIVE_OR_SPAM: ("Not a genuine report", "वास्तविक रिपोर्ट होइन"),
    RejectReason.OTHER: ("Other", "अन्य"),
}


class Reject(BaseModel):
    reason_code: RejectReason
    #: What the reporters are told, in the office's words.
    reason: str = Field(min_length=5, max_length=1000)


@router.post("/incidents/{incident_id}/reject")
async def reject(
    incident_id: str,
    payload: Reject,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(get_principal),
    notifier: report_updates.ReportNotifier = Depends(report_updates.get_report_notifier),
) -> dict[str, Any]:
    if not (
        principal.can(Permission.VERIFY_INCIDENT) or principal.can(Permission.RESOLVE_INCIDENT)
    ):
        raise HTTPException(status_code=403, detail="Not allowed to reject incidents")
    incident = await load_incident(session, incident_id, principal)
    if incident.operational_status == "MERGED":
        raise HTTPException(status_code=409, detail="This incident was merged into another")
    reason = payload.reason.strip()
    if len(reason) < 5:
        raise HTTPException(status_code=422, detail="Give the reason in a few words")
    try:
        previous = lifecycle.move(incident, IncidentStatus.DISMISSED)
    except lifecycle.IllegalTransition as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "CANNOT_REJECT", "message": str(exc)},
        ) from exc
    was_public = incident.public_visibility_status
    incident.public_visibility_status = PublicVisibilityState.SUPPRESSED
    incident.operational_status = "REJECTED"
    label_en, label_ne = REASON_TEXT[payload.reason_code]
    event = IncidentEvent(
        id=uuid.uuid4(),
        incident_id=incident.id,
        event_type="incident_rejected",
        previous_state=previous.value,
        new_state=IncidentStatus.DISMISSED.value,
        actor=str(principal.user_id),
        actor_user_id=principal.user_id,
        explanation=reason,
        event_metadata={
            "reason_code": payload.reason_code.value,
            "previous_public_state": was_public.value,
            "visible_to_reporter": True,
        },
        timestamp=datetime.now(UTC),
    )
    session.add(event)
    lifecycle.audit(
        session,
        incident,
        actor_user_id=principal.user_id,
        action="incident.reject",
        previous={"status": previous.value, "public_state": was_public.value},
        new={
            "status": IncidentStatus.DISMISSED.value,
            "public_state": PublicVisibilityState.SUPPRESSED.value,
            "reason_code": payload.reason_code.value,
        },
        reason=reason,
    )
    await enqueue_domain_event(
        session,
        aggregate_type="incident",
        aggregate_id=incident.id,
        event_type="incident.rejected",
        payload={"reason_code": payload.reason_code.value, "previous_status": previous.value},
    )
    writer = notifier.writer(session)
    notified = await report_updates.notify(
        writer,
        session,
        incident,
        event_id=event.id,
        what="REJECTED",
        text=report_updates.rejected_text(f"{label_en}. {reason}", f"{label_ne}। {reason}"),
    )
    await session.commit()
    await writer.send()
    await session.commit()  # the push answers
    return {
        "incident_id": str(incident.id),
        "status": IncidentStatus.DISMISSED.value,
        "reason_code": payload.reason_code.value,
        "reporters_notified": notified,
    }


__all__ = ["router"]
