"""Context enrichment service for incidents (Phase 1)."""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.criticality import extract_context_features
from app.application.geometry import geometry_to_point
from app.domain.gis_models import GISContextSnapshot
from app.domain.models import Incident

logger = logging.getLogger(__name__)


async def enrich_incident_context(
    incident_id: str,
    session: AsyncSession,
    dataset_version: str | None = None,
) -> dict[str, Any] | None:
    """Compute and persist GIS context features for an incident.

    Returns the computed feature dict, or ``None`` if the incident cannot be
    found or has no location.
    """
    stmt = select(Incident).where(Incident.id == incident_id)
    result = await session.execute(stmt)
    incident = result.scalars().first()
    if incident is None or incident.location is None:
        return None

    geo_point = geometry_to_point(incident.location)
    if geo_point is None:
        return None

    lat, lon = geo_point.latitude, geo_point.longitude

    features = await extract_context_features(session, lat, lon)

    snapshot = GISContextSnapshot(
        incident_id=incident.id,
        ward_id=features.ward_id,
        road_class=features.road_class,
        hospital_distance_m=features.hospital_distance_m,
        school_distance_m=features.school_distance_m,
        critical_facility_count_500m=features.critical_facility_count_500m,
        historical_incident_count_100m_12m=features.historical_incident_count_100m_12m,
        facility_count_500m=features.facility_count_500m,
        dataset_version=dataset_version,
    )
    session.add(snapshot)
    await session.flush()

    return {
        "ward_id": features.ward_id,
        "road_class": features.road_class,
        "hospital_distance_m": features.hospital_distance_m,
        "school_distance_m": features.school_distance_m,
        "critical_facility_count_500m": features.critical_facility_count_500m,
        "historical_incident_count_100m_12m": features.historical_incident_count_100m_12m,
        "facility_count_500m": features.facility_count_500m,
        "computed_at": snapshot.computed_at.isoformat() if snapshot.computed_at else None,
        "dataset_version": snapshot.dataset_version,
    }


__all__ = ["enrich_incident_context"]
