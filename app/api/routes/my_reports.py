"""A citizen's own reports and what became of them.

Only the signed-in user's observations are listed, and only the facts that user
needs: where their report stands and, once an incident is fixed, whether they
can still confirm or reopen it. Who the caller is comes from ``get_principal``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from geoalchemy2.shape import to_shape
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.core_models import IncidentObservation, MediaAsset
from app.domain.enums import IncidentStatus, PublicVerificationState
from app.domain.models import Incident, IncidentEvent, Observation
from app.infrastructure.database import get_db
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
    return {
        "resolution_type": metadata.get("resolution_type"),
        "note": event.explanation,
        "after_photo_recorded": photo is not None,
        # No public media URL service exists yet, so the photo itself cannot be shown.
        "after_photo_url": None,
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
    reports: list[dict[str, Any]] = []
    for observation, incident in rows.all():
        point = to_shape(observation.location) if observation.location is not None else None
        resolution = (
            await _resolution(session, incident)
            if incident is not None and incident.status is IncidentStatus.RESOLVED
            else None
        )
        reports.append(
            {
                "observation_id": str(observation.id),
                "client_id": observation.source_provider_id,
                "category": observation.submitter_category.value
                if observation.submitter_category
                else None,
                "description": observation.description,
                "latitude": point.y if point else None,
                "longitude": point.x if point else None,
                "observed_at": observation.observed_at,
                "received_at": observation.received_at,
                "incident": _incident_view(incident, resolution) if incident else None,
            }
        )
    return reports
