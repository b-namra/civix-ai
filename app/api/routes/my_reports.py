"""A citizen's own reports, what became of them, and the road each one is about.

``GET /observations/mine`` is the one "my reports" endpoint. It is the citizen
app's version (feat/citizen-app, commit 044031e), extended with the road fields:

* ``road_stretch_id``: the road the report was linked to, or null;
* ``road_status``: that road's verdict now, as an object the app reads:
  ``{"status": "LIKELY_BLOCKED", "label": "likely_blocked", "confidence", "reasons"}``.
  ``status`` is the rules' status (CLOSED, LIKELY_BLOCKED, CAUTION, OPEN, UNKNOWN);
  ``label`` is the four-word form (closed, likely_blocked, caution, ok);
* ``road_condition``: what the report told the road evidence service, if anything;
* ``incident.resolution.after_photo_url``: a signed, time-limited link once the
  incident is fixed (see ``GET /incidents/{id}/after-photo``);
* ``photo_ai``: what the damage detector said about the report's photos, or
  ``{"status": "not_assessed", "reason": ...}`` when photo AI is off (null: no photos).

Only the signed-in user's observations are listed. Who the caller is comes from
``get_principal``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from geoalchemy2.shape import to_shape
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.core_models import IncidentObservation, MediaAsset, ObservationMedia
from app.domain.enums import IncidentStatus, PublicVerificationState
from app.domain.models import Incident, IncidentEvent, Observation
from app.domain.report_categories import report_category
from app.infrastructure.config import settings
from app.infrastructure.database import get_db
from app.infrastructure.media_links import signed_download
from app.photoai.detector import load_detector
from app.photoai.jobs import photo_ai_view
from app.photoai.models import PhotoAssessment
from app.photocapture.capture import full_view as capture_view
from app.photocapture.capture import wards_by_id
from app.roadevidence.linking import road_verdict
from app.routing.service import get_routing_service
from app.security.auth import get_principal
from app.security.rbac import Principal
from app.services import lifecycle

router = APIRouter(tags=["my-reports"])


async def _resolution(session: AsyncSession, incident: Incident) -> dict[str, Any] | None:
    """What the municipality recorded when it marked the incident fixed."""
    event = await session.scalar(
        select(IncidentEvent)
        .where(
            IncidentEvent.incident_id == incident.id,
            IncidentEvent.event_type == "incident_resolved",
        )
        .order_by(IncidentEvent.timestamp.desc())
        .limit(1)
    )
    if event is None:
        return None
    metadata = event.event_metadata or {}
    photo_id = metadata.get("after_photo_media_asset_id")
    photo = await session.get(MediaAsset, photo_id) if photo_id else None
    url = None
    if photo is not None:
        url, _ = signed_download(
            photo.public_storage_key or photo.storage_key, settings.after_photo_url_seconds
        )
    return {
        "resolution_type": metadata.get("resolution_type"),
        "note": event.explanation,
        "after_photo_recorded": photo is not None,
        "after_photo_url": url,
    }


def _incident_view(incident: Incident, resolution: dict[str, Any] | None) -> dict[str, Any]:
    now = datetime.now(UTC)
    until = (
        incident.resolved_at + lifecycle.CONFIRMATION_WINDOW
        if incident.status is IncidentStatus.RESOLVED and incident.resolved_at
        else None
    )
    confirmed = incident.public_verification_status is PublicVerificationState.RESOLUTION_VERIFIED
    return {
        "id": str(incident.id),
        "status": incident.status.value,
        "resolved_at": incident.resolved_at,
        "confirmed_by_reporter": confirmed,
        "can_respond": bool(until and now <= until and not confirmed),
        "respond_until": until,
        "resolution": resolution,
    }


@router.get("/observations/mine")
async def my_reports(
    limit: int = Query(default=100, ge=1, le=200),
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(get_principal),
) -> list[dict[str, Any]]:
    rows = await session.execute(
        select(Observation, Incident)
        .outerjoin(IncidentObservation, IncidentObservation.observation_id == Observation.id)
        .outerjoin(Incident, Incident.id == IncidentObservation.incident_id)
        .where(Observation.submitting_user_id == principal.user_id)
        .order_by(Observation.received_at.desc().nullslast(), Observation.created_at.desc())
        .limit(limit)
    )
    service = get_routing_service()
    sent = {
        item.observation_id: item
        for item in await service.evidence_board.repository.items_by_reporter(
            str(principal.user_id), limit * 2
        )
        if item.observation_id
    }
    found = rows.all()
    ids = [observation.id for observation, _ in found]
    photo_order: dict[Any, list[str]] = {}
    for obs_id, media_id in (
        await session.execute(
            select(ObservationMedia.observation_id, ObservationMedia.media_asset_id)
            .where(ObservationMedia.observation_id.in_(ids))
            .order_by(ObservationMedia.position)
        )
    ).all():
        photo_order.setdefault(obs_id, []).append(str(media_id))
    # Everything the app recorded about each of the person's own photos.
    links = list(
        (
            await session.execute(
                select(ObservationMedia)
                .where(ObservationMedia.observation_id.in_(ids))
                .order_by(ObservationMedia.position)
            )
        ).scalars()
    )
    capture_wards = await wards_by_id(session, [link.capture_ward_id for link in links])
    own_photos: dict[Any, list[dict[str, Any]]] = {}
    for link in links:
        own_photos.setdefault(link.observation_id, []).append(
            {
                "media_asset_id": str(link.media_asset_id),
                "position": link.position,
                "capture": capture_view(link, capture_wards),
            }
        )
    assessments: dict[Any, list[PhotoAssessment]] = {}
    for row in (
        await session.execute(
            select(PhotoAssessment).where(PhotoAssessment.observation_id.in_(ids))
        )
    ).scalars():
        assessments.setdefault(row.observation_id, []).append(row)
    off_reason = load_detector().reason
    verdicts: dict[str, dict[str, Any]] = {}
    reports: list[dict[str, Any]] = []
    for observation, incident in found:
        point = to_shape(observation.location) if observation.location is not None else None
        resolution = (
            await _resolution(session, incident)
            if incident is not None and incident.status is IncidentStatus.RESOLVED
            else None
        )
        stretch = observation.road_stretch_id
        if stretch is not None and stretch not in verdicts:
            verdicts[stretch] = await road_verdict(service, stretch)
        road = sent.get(str(observation.id))
        reports.append(
            {
                "observation_id": str(observation.id),
                "client_id": observation.source_provider_id,
                "category": observation.submitter_category.value
                if observation.submitter_category
                else None,
                "report_category": report_category(observation.submitter_category),
                "description": observation.description,
                "latitude": point.y if point else None,
                "longitude": point.x if point else None,
                "observed_at": observation.observed_at,
                "received_at": observation.received_at,
                "via": (observation.provenance or {}).get("via", "REPORT"),
                "incident": _incident_view(incident, resolution) if incident else None,
                "road_stretch_id": stretch,
                "road_status": verdicts[stretch] if stretch is not None else None,
                "road_condition": road.condition.value if road else None,
                "photos": own_photos.get(observation.id, []),
                "photo_ai": photo_ai_view(
                    len(photo_order.get(observation.id, [])),
                    assessments.get(observation.id, []),
                    off_reason,
                    photo_order.get(observation.id),
                ),
            }
        )
    return reports
