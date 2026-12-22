"""Privacy-minimized citizen/public API."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from geoalchemy2 import Geography
from sqlalchemy import cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.geometry import geometry_to_point
from app.application.scoring import civic_pressure
from app.domain.core_models import Alert, IncidentObservation, MediaAsset, ObservationMedia
from app.domain.enums import ApprovalState, PublicVerificationState, PublicVisibilityState
from app.domain.models import Incident, Observation
from app.domain.report_categories import report_category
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
        "report_category": report_category(incident.canonical_category),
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


@router.get("/public/map/heatmap")
async def public_heatmap(
    latitude: float = Query(ge=-90, le=90),
    longitude: float = Query(ge=-180, le=180),
    radius_m: int = Query(default=12000, ge=500, le=20000),
    session: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """Build a public-safe heat surface solely from already-public incidents.

    Internal heat cells can contain private contributors and are never reused
    here. MapLibre blends these explainable points into a continuous surface.
    """

    target = func.ST_SetSRID(func.ST_MakePoint(longitude, latitude), 4326)
    result = await session.execute(
        select(Incident).where(
            Incident.public_visibility_status.in_(PUBLIC_STATES),
            func.ST_DWithin(
                cast(Incident.location, Geography),
                cast(target, Geography),
                radius_m,
            ),
        )
    )
    now = datetime.now(UTC)
    rows: list[dict[str, Any]] = []
    for incident in result.scalars().all():
        point = geometry_to_point(incident.location)
        if point is None:
            continue
        last_seen = incident.last_seen_at or incident.updated_at
        hours_old = max(0.0, (now - last_seen).total_seconds() / 3600)
        recency = max(0.1, 1 - hours_old / 72)
        verified = (
            1.0
            if incident.public_verification_status is PublicVerificationState.HUMAN_VERIFIED
            else 0.45
        )
        severity = incident.severity_score or 0
        impact = incident.impact_score or severity
        score = civic_pressure(
            severity=severity,
            impact=impact,
            confidence=incident.confidence or 0,
            recency=recency,
            verification=verified,
            road_disruption=impact if incident.road_segment_id else 0,
        )
        rows.append(
            {
                "id": str(incident.id),
                "name": (incident.subtype or incident.canonical_category.value).replace("_", " "),
                "latitude": point.latitude,
                "longitude": point.longitude,
                "score": score.score,
                "level": "SEVERE"
                if score.score >= 0.8
                else "SIGNIFICANT"
                if score.score >= 0.6
                else "ELEVATED"
                if score.score >= 0.35
                else "NORMAL",
                "rainfall": None,
                "observed": True,
                "incident_ids": [str(incident.id)],
                "components": [
                    {
                        "label": label.replace("_", " ").title(),
                        "value": value,
                        "explanation": {
                            "severity": "Published incident severity",
                            "impact": "Published accessibility and exposure impact",
                            "confidence": "Evidence confidence after source weighting",
                            "recency": "Recent confirmations carry more weight",
                            "verification": (
                                "Municipal verification is weighted above provisional evidence"
                            ),
                            "road_disruption": "Published road accessibility effect",
                        }[label],
                    }
                    for label, value in score.components.items()
                ],
                "computed_at": now,
                "score_version": score.version,
            }
        )
    return rows


@router.get("/public/alerts")
async def public_alerts(
    latitude: float = Query(ge=-90, le=90),
    longitude: float = Query(ge=-180, le=180),
    radius_m: int = Query(default=12000, ge=500, le=20000),
    session: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """Return only approved, published, geographically relevant alerts."""

    target = func.ST_SetSRID(func.ST_MakePoint(longitude, latitude), 4326)
    now = datetime.now(UTC)
    result = await session.execute(
        select(Alert, Incident)
        .join(Incident, Alert.incident_id == Incident.id)
        .where(
            Alert.approval_state == ApprovalState.PUBLISHED,
            Alert.published_at.is_not(None),
            (Alert.expires_at.is_(None) | (Alert.expires_at > now)),
            Incident.public_visibility_status.in_(PUBLIC_STATES),
            func.ST_DWithin(
                cast(Incident.location, Geography),
                cast(target, Geography),
                radius_m,
            ),
        )
        .order_by(Alert.published_at.desc())
        .limit(100)
    )
    return [
        {
            "id": str(alert.id),
            "title": (incident.subtype or incident.canonical_category.value).replace("_", " "),
            "body": alert.draft_text,
            "severity": alert.severity,
            "area": "Relevant public map area",
            "issued_at": alert.published_at,
            "incident_id": str(incident.id),
            "zone_id": str(incident.id),
        }
        for alert, incident in result.all()
    ]
