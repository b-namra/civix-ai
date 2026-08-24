"""Privacy-minimized citizen/public API."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from geoalchemy2 import Geography
from sqlalchemy import cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.geometry import geometry_to_point
from app.domain.core_models import IncidentObservation, MediaAsset, ObservationMedia
from app.domain.enums import PublicVisibilityState
from app.domain.models import Incident, Observation
from app.infrastructure.database import get_db

router = APIRouter(tags=["public"])

PUBLIC_STATES = (
    PublicVisibilityState.COMMUNITY_REPORTED,
    PublicVisibilityState.AI_PROVISIONAL,
    PublicVisibilityState.VERIFIED_PUBLIC,
    PublicVisibilityState.PUBLIC_ALERT,
    PublicVisibilityState.RESOLVED_PUBLIC,
)


async def _public_media(session: AsyncSession, incident_id: object) -> list[str]:
    result = await session.execute(
        select(MediaAsset.public_storage_key)
        .join(ObservationMedia, ObservationMedia.media_asset_id == MediaAsset.id)
        .join(Observation, Observation.id == ObservationMedia.observation_id)
        .join(IncidentObservation, IncidentObservation.observation_id == Observation.id)
        .where(
            IncidentObservation.incident_id == incident_id,
            MediaAsset.public_storage_key.is_not(None),
            MediaAsset.privacy_processing_state == "COMPLETE",
        )
    )
    return [value for value in result.scalars().all() if value]


async def _serialize(session: AsyncSession, incident: Incident) -> dict[str, Any]:
    point = geometry_to_point(incident.location)
    return {
        "id": str(incident.id),
        "category": incident.canonical_category.value,
        "subtype": incident.subtype,
        "latitude": point.latitude if point else None,
        "longitude": point.longitude if point else None,
        "severity": incident.severity_score,
        "confidence": incident.confidence,
        "first_seen_at": incident.first_seen_at,
        "last_seen_at": incident.last_seen_at,
        "public_state": incident.public_visibility_status.value,
        "status": incident.status.value,
        "observation_count": incident.observation_count,
        "public_media": await _public_media(session, incident.id),
    }


@router.get("/public/nearby")
async def public_nearby(
    latitude: float = Query(ge=-90, le=90),
    longitude: float = Query(ge=-180, le=180),
    radius_m: int = Query(default=3000, ge=100, le=20000),
    limit: int = Query(default=100, ge=1, le=250),
    session: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    target = func.ST_SetSRID(func.ST_MakePoint(longitude, latitude), 4326)
    result = await session.execute(
        select(Incident)
        .where(
            Incident.public_visibility_status.in_(PUBLIC_STATES),
            func.ST_DWithin(
                cast(Incident.location, Geography),
                cast(target, Geography),
                radius_m,
            ),
        )
        .order_by(Incident.priority_score.desc().nullslast())
        .limit(limit)
    )
    return [await _serialize(session, incident) for incident in result.scalars().all()]


@router.get("/public/incident/{incident_id}")
async def public_incident(
    incident_id: str,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    result = await session.execute(
        select(Incident).where(
            Incident.id == incident_id,
            Incident.public_visibility_status.in_(PUBLIC_STATES),
        )
    )
    incident = result.scalars().first()
    if incident is None:
        # A private/suppressed record is indistinguishable from a missing one.
        raise HTTPException(status_code=404, detail="Incident not found")
    return await _serialize(session, incident)
