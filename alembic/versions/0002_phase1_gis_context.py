"""Phase 1 GIS context schema: road segments, admin boundaries, facilities, POIs and context snapshots.

Revision ID: 0002_phase1_gis_context
Revises: 0001_phase0a_initial
Create Date: 2026-08-22
"""

from __future__ import annotations

from typing import Sequence, Union

import geoalchemy2
from alembic import op
from sqlalchemy import Column, Float, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Connection

revision: str = "0002_phase1_gis_context"
down_revision: Union[str, None] = "0001_phase0a_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SRID = 4326


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")

    op.execute(
        """
        CREATE TABLE road_segments (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            osm_id VARCHAR(64) NOT NULL UNIQUE,
            name VARCHAR(255),
            road_class VARCHAR(64) NOT NULL,
            geometry GEOMETRY(LINESTRING, 4326),
            metadata JSONB,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_road_segments_geometry ON road_segments USING gist (geometry)"
    )
    op.execute("CREATE INDEX ix_road_segments_osm_id ON road_segments (osm_id)")
    op.execute("CREATE INDEX ix_road_segments_road_class ON road_segments (road_class)")

    op.execute(
        """
        CREATE TABLE administrative_boundaries (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            osm_id VARCHAR(64) NOT NULL UNIQUE,
            name VARCHAR(255),
            boundary_type VARCHAR(64) NOT NULL,
            admin_level INTEGER,
            parent_id UUID REFERENCES administrative_boundaries(id) ON DELETE SET NULL,
            geometry GEOMETRY(POLYGON, 4326),
            metadata JSONB,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_administrative_boundaries_geometry ON administrative_boundaries USING gist (geometry)"
    )
    op.execute("CREATE INDEX ix_administrative_boundaries_osm_id ON administrative_boundaries (osm_id)")
    op.execute("CREATE INDEX ix_administrative_boundaries_boundary_type ON administrative_boundaries (boundary_type)")
    op.execute("CREATE INDEX ix_administrative_boundaries_admin_level ON administrative_boundaries (admin_level)")

    op.execute(
        """
        CREATE TABLE critical_facilities (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            osm_id VARCHAR(64) NOT NULL UNIQUE,
            name VARCHAR(255),
            facility_type VARCHAR(64) NOT NULL,
            geometry GEOMETRY(POINT, 4326),
            metadata JSONB,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_critical_facilities_geometry ON critical_facilities USING gist (geometry)"
    )
    op.execute("CREATE INDEX ix_critical_facilities_osm_id ON critical_facilities (osm_id)")
    op.execute("CREATE INDEX ix_critical_facilities_facility_type ON critical_facilities (facility_type)")

    op.execute(
        """
        CREATE TABLE points_of_interest (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            osm_id VARCHAR(64) NOT NULL UNIQUE,
            name VARCHAR(255),
            poi_type VARCHAR(64) NOT NULL,
            geometry GEOMETRY(POINT, 4326),
            metadata JSONB,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_points_of_interest_geometry ON points_of_interest USING gist (geometry)"
    )
    op.execute("CREATE INDEX ix_points_of_interest_osm_id ON points_of_interest (osm_id)")
    op.execute("CREATE INDEX ix_points_of_interest_poi_type ON points_of_interest (poi_type)")

    op.execute(
        """
        CREATE TABLE gis_context_snapshots (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            incident_id UUID REFERENCES incidents(id) ON DELETE SET NULL,
            ward_id VARCHAR(64),
            road_class VARCHAR(64),
            hospital_distance_m FLOAT,
            school_distance_m FLOAT,
            critical_facility_count_500m INTEGER NOT NULL DEFAULT 0,
            historical_incident_count_100m_12m INTEGER NOT NULL DEFAULT 0,
            facility_count_500m INTEGER NOT NULL DEFAULT 0,
            computed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            dataset_version VARCHAR(255),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX ix_gis_context_snapshots_incident_id ON gis_context_snapshots (incident_id)")
    op.execute("CREATE INDEX ix_gis_context_snapshots_ward_id ON gis_context_snapshots (ward_id)")
    op.execute("CREATE INDEX ix_gis_context_snapshots_road_class ON gis_context_snapshots (road_class)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS gis_context_snapshots CASCADE")
    op.execute("DROP TABLE IF EXISTS points_of_interest CASCADE")
    op.execute("DROP TABLE IF EXISTS critical_facilities CASCADE")
    op.execute("DROP TABLE IF EXISTS administrative_boundaries CASCADE")
    op.execute("DROP TABLE IF EXISTS road_segments CASCADE")
