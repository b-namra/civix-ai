"""Integration tests for GIS context (Phase 1).

These tests require a live PostGIS database with the Phase 1 schema applied.
When ``DATABASE_URL`` is not set they are skipped gracefully.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.application.criticality import extract_context_features
from app.domain import (
    gis_models,  # noqa: F401
    models,
)
from app.domain.enums import IncidentCategory, IncidentStatus
from app.domain.gis_models import GISContextSnapshot
from app.services.context_enrichment import enrich_incident_context


def _point(lon: float = 85.325, lat: float = 27.70) -> object:
    from geoalchemy2.shape import from_shape
    from shapely.geometry import Point

    return from_shape(Point(lon, lat), srid=4326)


@pytest.mark.asyncio
async def test_spatial_road_query(db_session) -> None:
    from app.domain.gis_models import RoadSegment
    from app.infrastructure.database import init_db

    await init_db()
    segment = RoadSegment(
        osm_id="way/test-1",
        name="Test Road",
        road_class="primary",
        geometry=_point(),
        osm_metadata={},
    )
    db_session.add(segment)
    await db_session.commit()

    features = await extract_context_features(db_session, 27.70, 85.325)
    assert features.road_class == "primary"


@pytest.mark.asyncio
async def test_spatial_facility_queries(db_session) -> None:
    from app.domain.gis_models import CriticalFacility, PointOfInterest
    from app.infrastructure.database import init_db

    await init_db()
    facility = CriticalFacility(
        osm_id="node/test-fac",
        name="Test Hospital",
        facility_type="hospital",
        geometry=_point(),
        osm_metadata={},
    )
    db_session.add(facility)
    poi = PointOfInterest(
        osm_id="node/test-poi",
        name="Test POI",
        poi_type="tourism",
        geometry=_point(),
        osm_metadata={},
    )
    db_session.add(poi)
    await db_session.commit()

    features = await extract_context_features(db_session, 27.70, 85.325)
    assert features.hospital_distance_m is not None
    assert features.critical_facility_count_500m >= 1
    assert features.facility_count_500m >= 2


@pytest.mark.asyncio
async def test_enrichment_creates_snapshot(db_session) -> None:
    from app.infrastructure.database import init_db

    await init_db()
    incident = models.Incident(
        canonical_category=IncidentCategory.POTHOLE,
        location=_point(),
        status=IncidentStatus.DETECTED,
    )
    db_session.add(incident)
    await db_session.commit()
    await db_session.refresh(incident)

    result = await enrich_incident_context(str(incident.id), db_session, dataset_version="test")
    assert result is not None
    assert result["ward_id"] is None
    assert result["computed_at"] is not None

    row = await db_session.execute(
        select(GISContextSnapshot).where(GISContextSnapshot.incident_id == incident.id)
    )
    snapshot = row.scalars().first()
    assert snapshot is not None


__all__ = [
    "test_spatial_road_query",
    "test_spatial_facility_queries",
    "test_enrichment_creates_snapshot",
]
