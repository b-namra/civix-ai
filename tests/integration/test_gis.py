"""Integration tests for GIS context (Phase 1).

These tests require a live PostGIS database with the Phase 1 schema applied.
When ``DATABASE_URL`` is not set they are skipped gracefully.
"""

from __future__ import annotations

from uuid import uuid4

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


def _line(lon: float = 85.325, lat: float = 27.70) -> object:
    from geoalchemy2.shape import from_shape
    from shapely.geometry import LineString

    return from_shape(LineString([(lon - 0.001, lat), (lon + 0.001, lat)]), srid=4326)


@pytest.mark.asyncio
async def test_spatial_road_query(db_session) -> None:
    from app.domain.gis_models import RoadSegment

    segment = RoadSegment(
        osm_id=f"way/test-{uuid4()}",
        name="Test Road",
        road_class="primary",
        geometry=_line(),
        osm_metadata={},
    )
    db_session.add(segment)
    await db_session.commit()

    features = await extract_context_features(db_session, 27.70, 85.325)
    assert features.road_class == "primary"


@pytest.mark.asyncio
async def test_spatial_facility_queries(db_session) -> None:
    from app.domain.gis_models import CriticalFacility, PointOfInterest

    facility = CriticalFacility(
        osm_id=f"node/test-fac-{uuid4()}",
        name="Test Hospital",
        facility_type="hospital",
        geometry=_point(),
        osm_metadata={},
    )
    db_session.add(facility)
    poi = PointOfInterest(
        osm_id=f"node/test-poi-{uuid4()}",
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


@pytest.mark.asyncio
async def test_list_critical_facilities_endpoint(api_client, db_session) -> None:
    from app.domain.gis_models import CriticalFacility

    facility = CriticalFacility(
        osm_id=f"node/api-facility-{uuid4()}",
        name="API Test Fire Station",
        facility_type="fire",
        geometry=_point(),
        osm_metadata={"operator": "test"},
    )
    db_session.add(facility)
    await db_session.commit()

    response = await api_client.get("/api/v1/gis/facilities?facility_type=fire")
    assert response.status_code == 200
    body = response.json()
    assert any(item["id"] == str(facility.id) for item in body)
    assert any(item["location"]["latitude"] == 27.70 for item in body)


__all__ = [
    "test_spatial_road_query",
    "test_spatial_facility_queries",
    "test_enrichment_creates_snapshot",
    "test_list_critical_facilities_endpoint",
]
