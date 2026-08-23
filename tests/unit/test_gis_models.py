"""Unit tests for GIS domain models (Phase 1)."""

from __future__ import annotations

import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import LineString, Point, Polygon

from app.domain.gis_models import (
    SRID_WGS84,
    AdministrativeBoundary,
    CriticalFacility,
    GISContextSnapshot,
    PointOfInterest,
    RoadSegment,
    Waterway,
)


def _linestring() -> object:
    return from_shape(LineString([(85.325, 27.70), (85.335, 27.71)]), srid=SRID_WGS84)


def _point() -> object:
    return from_shape(Point(85.325, 27.70), srid=SRID_WGS84)


def _polygon() -> object:
    return from_shape(
        Polygon(
            [
                (85.30, 27.69),
                (85.35, 27.69),
                (85.35, 27.72),
                (85.30, 27.72),
                (85.30, 27.69),
            ]
        ),
        srid=SRID_WGS84,
    )


def test_road_segment_creation() -> None:
    segment = RoadSegment(
        osm_id="way/123",
        name="Ring Road",
        road_class="primary",
        geometry=_linestring(),
        osm_metadata={"highway": "primary"},
    )
    assert segment.osm_id == "way/123"
    assert segment.road_class == "primary"
    assert segment.name == "Ring Road"


def test_administrative_boundary_creation() -> None:
    boundary = AdministrativeBoundary(
        osm_id="relation/456",
        name="Kathmandu Metropolitan City",
        boundary_type="municipality",
        admin_level=6,
        geometry=_polygon(),
        osm_metadata={"admin_level": "6"},
    )
    assert boundary.boundary_type == "municipality"
    assert boundary.admin_level == 6


def test_critical_facility_creation() -> None:
    facility = CriticalFacility(
        osm_id="node/789",
        name="Bir Hospital",
        facility_type="hospital",
        geometry=_point(),
        osm_metadata={"amenity": "hospital"},
    )
    assert facility.facility_type == "hospital"
    assert facility.name == "Bir Hospital"


def test_point_of_interest_creation() -> None:
    poi = PointOfInterest(
        osm_id="node/999",
        name="Thamel Restaurant",
        poi_type="tourism",
        geometry=_point(),
        osm_metadata={"tourism": "hotel"},
    )
    assert poi.poi_type == "tourism"


def test_gis_context_snapshot_defaults() -> None:
    count_col = GISContextSnapshot.__table__.c.critical_facility_count_500m
    incident_col = GISContextSnapshot.__table__.c.historical_incident_count_100m_12m
    facility_col = GISContextSnapshot.__table__.c.facility_count_500m
    assert count_col.default is not None
    assert count_col.default.arg == 0
    assert incident_col.default is not None
    assert incident_col.default.arg == 0
    assert facility_col.default is not None
    assert facility_col.default.arg == 0


def test_gis_context_snapshot_with_values() -> None:
    snapshot = GISContextSnapshot(
        ward_id="ward-12",
        road_class="primary",
        hospital_distance_m=250.5,
        school_distance_m=120.0,
        critical_facility_count_500m=3,
        historical_incident_count_100m_12m=1,
        facility_count_500m=5,
        dataset_version="2024-01",
    )
    assert snapshot.ward_id == "ward-12"
    assert snapshot.road_class == "primary"
    assert snapshot.hospital_distance_m == pytest.approx(250.5)
    assert snapshot.school_distance_m == pytest.approx(120.0)
    assert snapshot.critical_facility_count_500m == 3
    assert snapshot.historical_incident_count_100m_12m == 1
    assert snapshot.facility_count_500m == 5
    assert snapshot.dataset_version == "2024-01"


def test_road_segment_has_gist_index_on_geometry() -> None:
    assert any(idx.name == "ix_road_segments_geometry" for idx in RoadSegment.__table__.indexes)


def test_administrative_boundary_has_gist_index_on_geometry() -> None:
    assert any(
        idx.name == "ix_administrative_boundaries_geometry"
        for idx in AdministrativeBoundary.__table__.indexes
    )


def test_critical_facility_has_gist_index_on_geometry() -> None:
    assert any(
        idx.name == "ix_critical_facilities_geometry" for idx in CriticalFacility.__table__.indexes
    )


def test_point_of_interest_has_gist_index_on_geometry() -> None:
    assert any(
        idx.name == "ix_points_of_interest_geometry" for idx in PointOfInterest.__table__.indexes
    )


def test_waterway_has_gist_index_and_source_identity() -> None:
    waterway = Waterway(
        osm_id="way/42",
        name="Demo stream",
        waterway_type="stream",
        geometry=_linestring(),
        osm_metadata={"source": "OpenStreetMap"},
    )
    assert waterway.osm_id == "way/42"
    assert any(idx.name == "ix_waterways_geometry" for idx in Waterway.__table__.indexes)


__all__ = [
    "test_road_segment_creation",
    "test_administrative_boundary_creation",
    "test_critical_facility_creation",
    "test_point_of_interest_creation",
    "test_gis_context_snapshot_defaults",
    "test_gis_context_snapshot_with_values",
    "test_road_segment_has_gist_index_on_geometry",
    "test_administrative_boundary_has_gist_index_on_geometry",
    "test_critical_facility_has_gist_index_on_geometry",
    "test_point_of_interest_has_gist_index_on_geometry",
    "test_waterway_has_gist_index_and_source_identity",
]
