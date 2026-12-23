"""Before and after a citizen reports: similar problems, "me too", and the timeline.

* ``GET /reports/similar``: open, public incidents near a spot, so the app can ask
  "is it one of these?" before a new report is sent.
* ``POST /incidents/{id}/me-too``: the caller saw the same problem. It counts as a
  report of that incident (once per person; a second press changes nothing).
* ``GET /observations/mine/{id}/timeline``: what happened to one of the caller's
  reports, in steps the reporter may see, with the office's notes for them.
* ``POST /incidents/{id}/reporter-notes``: staff write a note that every reporter of
  the incident sees on their timeline and gets as an alert.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from geoalchemy2 import Geography
from geoalchemy2.shape import from_shape, to_shape
from pydantic import BaseModel, Field
from shapely.geometry import Point
from sqlalchemy import cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.account import report_updates
from app.api.incident_access import load_incident
from app.api.routes.public import PUBLIC_STATES, _public_media
from app.domain.core_models import IncidentObservation
from app.domain.enums import (
    FusionDecision,
    IncidentStatus,
    ObservationDataType,
    ObservationSourceType,
)
from app.domain.models import Incident, IncidentEvent, Observation
from app.domain.report_categories import incident_category, report_category
from app.infrastructure.database import get_db
from app.roadevidence.reporting import (
    RateLimited,
    RateLimiter,
    RateLimiterUnavailable,
    check_report_limits,
    client_address,
    get_report_limiter,
    keyed_hash,
)
from app.security.auth import get_principal, optional_principal
from app.security.rbac import Permission, Principal
from app.services import lifecycle
from app.services.report_pipeline import lock_municipality

router = APIRouter(tags=["report-assist"])

CLOSED = (IncidentStatus.RESOLVED, IncidentStatus.DISMISSED)
ME_TOO_MAX_M = 1000.0
ME_TOO_VERSION = "me-too-1"
NOTE_PERMISSIONS = (
    Permission.VERIFY_INCIDENT,
    Permission.ASSIGN_INCIDENT,
    Permission.RESOLVE_INCIDENT,
)


def _distance(lat: float, lon: float) -> Any:
    here = func.ST_SetSRID(func.ST_MakePoint(lon, lat), 4326)
    return func.ST_Distance(cast(Incident.location, Geography), cast(here, Geography))


async def _reported_by(
    session: AsyncSession, user_id: uuid.UUID, incident_ids: list[uuid.UUID]
) -> dict[uuid.UUID, uuid.UUID]:
    """incident id -> one of this user's reports of it."""
    if not incident_ids:
        return {}
    rows = await session.execute(
        select(IncidentObservation.incident_id, Observation.id)
        .join(Observation, Observation.id == IncidentObservation.observation_id)
        .where(
            IncidentObservation.incident_id.in_(incident_ids),
            Observation.submitting_user_id == user_id,
        )
    )
    found = {incident_id: obs_id for incident_id, obs_id in rows.all()}
    direct = await session.execute(
        select(Observation.incident_id, Observation.id).where(
            Observation.incident_id.in_(incident_ids), Observation.submitting_user_id == user_id
        )
    )
    for incident_id, obs_id in direct.all():
        found.setdefault(incident_id, obs_id)
    return found


@router.get("/reports/similar")
async def similar(
    lat: float = Query(ge=-90, le=90),
    lon: float = Query(ge=-180, le=180),
    category: str | None = Query(default=None, max_length=40),
    radius_m: int = Query(default=150, ge=25, le=1000),
    limit: int = Query(default=5, ge=1, le=20),
    session: AsyncSession = Depends(get_db),
    principal: Principal | None = Depends(optional_principal),
) -> dict[str, Any]:
    """Open public incidents near the spot: same category first, then nearest."""
    wanted = report_category(incident_category(category)) if category else None
    if category and wanted is None:
        raise HTTPException(status_code=422, detail="Unknown category")
    here = func.ST_SetSRID(func.ST_MakePoint(lon, lat), 4326)
    distance = _distance(lat, lon).label("distance")
    rows = (
        await session.execute(
            select(Incident, distance)
            .where(
                Incident.public_visibility_status.in_(PUBLIC_STATES),
                Incident.status.not_in(CLOSED),
                func.ST_DWithin(
                    cast(Incident.location, Geography), cast(here, Geography), radius_m
                ),
            )
            .order_by(distance)
            .limit(50)
        )
    ).all()
    mine = (
        await _reported_by(session, principal.user_id, [i.id for i, _ in rows]) if principal else {}
    )
    found = []
    for incident, metres in rows:
        kind = report_category(incident.canonical_category)
        found.append(
            {
                "id": str(incident.id),
                "category": incident.canonical_category.value,
                "report_category": kind,
                "same_category": wanted is not None and kind == wanted,
                "distance_m": round(float(metres), 1),
                "status": incident.status.value,
                "report_count": incident.observation_count,
                "last_seen_at": incident.last_seen_at,
                "public_media": await _public_media(session, incident.id),
                "you_reported": incident.id in mine,
            }
        )
    found.sort(key=lambda item: (not item["same_category"], item["distance_m"]))
    found = found[:limit]
    return {
        "radius_m": radius_m,
        "incidents": found,
        "suggest_me_too": any(i["same_category"] and not i["you_reported"] for i in found),
    }


class MeToo(BaseModel):
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    note: str | None = Field(default=None, max_length=500)
    #: The app's own id for this press, so a retry after a lost answer is one report.
    source_id: str | None = Field(default=None, max_length=128)


@router.post("/incidents/{incident_id}/me-too", status_code=201)
async def me_too(
    incident_id: uuid.UUID,
    payload: MeToo,
    request: Request,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(get_principal),
    limiter: RateLimiter = Depends(get_report_limiter),
) -> Any:
    incident = await session.scalar(
        select(Incident).where(
            Incident.id == incident_id, Incident.public_visibility_status.in_(PUBLIC_STATES)
        )
    )
    if incident is None or incident.municipality_id is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    if (payload.latitude is None) != (payload.longitude is None):
        raise HTTPException(status_code=422, detail="Give both latitude and longitude, or neither")

    await lock_municipality(session, incident.municipality_id)
    await session.refresh(incident)
    earlier = (await _reported_by(session, principal.user_id, [incident.id])).get(incident.id)
    if earlier is not None:
        return JSONResponse(
            status_code=200,
            content={
                "observation_id": str(earlier),
                "incident_id": str(incident.id),
                "duplicate": True,
                "report_count": incident.observation_count,
            },
        )
    if incident.status in CLOSED:
        raise HTTPException(
            status_code=409,
            detail={"code": "INCIDENT_CLOSED", "message": "This problem is already closed."},
        )

    if payload.latitude is not None and payload.longitude is not None:
        far = await session.scalar(
            select(_distance(payload.latitude, payload.longitude)).where(Incident.id == incident.id)
        )
        if far is not None and float(far) > ME_TOO_MAX_M:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "TOO_FAR",
                    "message": "You are too far from this problem to confirm it.",
                    "max_m": ME_TOO_MAX_M,
                },
            )
        location: Any = from_shape(Point(payload.longitude, payload.latitude), srid=4326)
    else:
        location = incident.location

    try:
        await check_report_limits(
            limiter,
            account=str(principal.user_id),
            source_key=keyed_hash(client_address(request), "address"),
        )
    except RateLimited as exc:
        raise HTTPException(
            status_code=429,
            detail={"code": "RATE_LIMITED", "message": "Too many reports. Try again later."},
            headers={"Retry-After": str(exc.retry_after)},
        ) from exc
    except RateLimiterUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "REPORTS_UNAVAILABLE", "message": "Reports are unavailable."},
        ) from exc

    now = datetime.now(UTC)
    observation = Observation(
        municipality_id=incident.municipality_id,
        submitting_user_id=principal.user_id,
        source_type=ObservationSourceType.CITIZEN,
        source_provider_id=payload.source_id,
        data_type=ObservationDataType.TEXT,
        event_category=incident.canonical_category,
        submitter_category=incident.canonical_category,
        location=location,
        observed_at=now,
        received_at=now,
        description=payload.note,
        provenance={"kind": "CITIZEN_SUBMISSION", "via": "ME_TOO"},
        incident_id=incident.id,
    )
    session.add(observation)
    await session.flush()
    session.add(
        IncidentObservation(
            incident_id=incident.id,
            observation_id=observation.id,
            fusion_decision=FusionDecision.SAME_INCIDENT,
            fusion_score=None,
            score_version=ME_TOO_VERSION,
            explanation={"outcome": "ME_TOO", "reasons": ["reporter_confirmed_existing"]},
            linked_by_user_id=principal.user_id,
        )
    )
    incident.observation_count += 1
    incident.last_seen_at = max(incident.last_seen_at or now, now)
    session.add(
        IncidentEvent(
            incident_id=incident.id,
            event_type="observation_attached",
            previous_state=incident.status.value,
            new_state=incident.status.value,
            explanation="me_too",
            event_metadata={"observation_id": str(observation.id), "outcome": "ME_TOO"},
            timestamp=now,
        )
    )
    await session.commit()
    return {
        "observation_id": str(observation.id),
        "incident_id": str(incident.id),
        "duplicate": False,
        "report_count": incident.observation_count,
    }


# ------------------------------------------------------------------ the timeline

#: Incident events the reporter sees, and the step each becomes.
STEPS = {
    "incident_created": "logged",
    "merge_review_required": "logged",
    "observation_attached": "joined",
    "incident_acknowledged": "acknowledged",
    "incident_assigned": "assigned",
    "work_started": "work_started",
    "incident_resolved": "resolved",
    "resolution_confirmed": "confirmed",
    "incident_reopened": "reopened",
    "incident_rejected": "rejected",
    "reporter_note": "note",
}


def _step(event: IncidentEvent, observation_id: str) -> dict[str, Any] | None:
    metadata = event.event_metadata or {}
    kind = STEPS.get(event.event_type)
    if event.event_type == "human_review" and event.new_state == IncidentStatus.VERIFIED.value:
        kind = "verified"
    if kind is None:
        return None
    if kind in {"logged", "joined"}:
        if metadata.get("observation_id") != observation_id:
            return None  # someone else's report
        if metadata.get("outcome") == "ME_TOO":
            kind = "me_too"
    step: dict[str, Any] = {"type": kind, "at": event.timestamp, "status": event.new_state}
    if kind == "resolved":
        step["note"] = event.explanation
        step["resolution_type"] = metadata.get("resolution_type")
        step["after_photo_recorded"] = bool(metadata.get("after_photo_media_asset_id"))
    elif kind in {"rejected", "note"}:
        step["note"] = event.explanation
        if kind == "rejected":
            step["reason_code"] = metadata.get("reason_code")
    elif kind == "reopened":
        step["by_reporter"] = bool(metadata.get("by_reporter"))
    return step


@router.get("/observations/mine/{observation_id}/timeline")
async def my_report_timeline(
    observation_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    observation = await session.get(Observation, observation_id)
    if observation is None or observation.submitting_user_id != principal.user_id:
        raise HTTPException(status_code=404, detail="Report not found")
    # The link moves when problems are merged; the report's own column may not.
    incident_id = (
        await session.scalar(
            select(IncidentObservation.incident_id).where(
                IncidentObservation.observation_id == observation.id
            )
        )
        or observation.incident_id
    )
    steps: list[dict[str, Any]] = [
        {"type": "received", "at": observation.received_at or observation.created_at}
    ]
    incident = await session.get(Incident, incident_id) if incident_id else None
    if incident is not None:
        # Merged problems: the report's earlier incident's steps come first.
        merged_from = [
            uuid.UUID(str(m["source_incident_id"]))
            for m in (
                await session.execute(
                    select(IncidentEvent.event_metadata).where(
                        IncidentEvent.incident_id == incident.id,
                        IncidentEvent.event_type == "merge_received",
                    )
                )
            ).scalars()
            if m and m.get("source_incident_id")
        ]
        events = (
            await session.execute(
                select(IncidentEvent)
                .where(
                    or_(
                        IncidentEvent.incident_id == incident.id,
                        IncidentEvent.incident_id.in_(merged_from),
                    )
                )
                .order_by(IncidentEvent.timestamp, IncidentEvent.id)
            )
        ).scalars()
        for event in events:
            step = _step(event, str(observation.id))
            if step is not None:
                steps.append(step)
            if event.event_type == "merged_into" and event.incident_id in merged_from:
                steps.append({"type": "combined", "at": event.timestamp, "status": None})
    stored: Any = observation.location
    point = to_shape(stored) if stored is not None else None
    return {
        "observation_id": str(observation.id),
        "incident_id": str(incident.id) if incident else None,
        "status": incident.status.value if incident else None,
        "via": (observation.provenance or {}).get("via", "REPORT"),
        "latitude": point.y if point else None,
        "longitude": point.x if point else None,
        "steps": steps,
    }


# ------------------------------------------------------------- notes for reporters


class ReporterNote(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    #: Also show it on the public incident page. Reporters see it either way.
    public: bool = False


@router.post("/incidents/{incident_id}/reporter-notes", status_code=201)
async def add_reporter_note(
    incident_id: str,
    payload: ReporterNote,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(get_principal),
    notifier: report_updates.ReportNotifier = Depends(report_updates.get_report_notifier),
) -> dict[str, Any]:
    if not any(principal.can(permission) for permission in NOTE_PERMISSIONS):
        raise HTTPException(status_code=403, detail="Not allowed to write to reporters")
    incident = await load_incident(session, incident_id, principal)
    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=422, detail="The note is empty")
    event = IncidentEvent(
        id=uuid.uuid4(),
        incident_id=incident.id,
        event_type="reporter_note",
        previous_state=incident.status.value,
        new_state=incident.status.value,
        actor=str(principal.user_id),
        actor_user_id=principal.user_id,
        explanation=text,
        event_metadata={"visible_to_reporter": True, "public": payload.public},
        timestamp=datetime.now(UTC),
    )
    session.add(event)
    lifecycle.audit(
        session,
        incident,
        actor_user_id=principal.user_id,
        action="incident.reporter_note",
        previous=None,
        new={"event_id": str(event.id)},
        reason=None,
    )
    writer = notifier.writer(session)
    notified = await report_updates.notify(
        writer,
        session,
        incident,
        event_id=event.id,
        what="NOTE",
        text=report_updates.note_text(text),
    )
    await session.commit()
    await writer.send()
    await session.commit()  # the push answers
    return {"event_id": str(event.id), "reporters_notified": notified}


__all__ = ["router"]
