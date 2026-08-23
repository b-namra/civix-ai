"""Phase 2 flood-aware routing topology, evidence and route audit tables.

Revision ID: 0003_phase2_flood_routing
Revises: 0002_phase1_gis_context
Create Date: 2026-08-23
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0003_phase2_flood_routing"
down_revision: str | None = "0002_phase1_gis_context"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE TYPE routingmode AS ENUM ('FASTEST', 'SAFEST')")
    op.execute(
        "CREATE TYPE roadcondition AS ENUM ('PASSABLE', 'SHALLOW', 'DIFFICULT', 'DANGEROUS', 'IMPASSABLE')"
    )
    op.execute("CREATE TYPE evidencestatus AS ENUM ('PENDING', 'VERIFIED', 'REJECTED', 'EXPIRED')")
    op.execute(
        "CREATE TYPE roadevidencesource AS ENUM ('CITIZEN_REPORT', 'MUNICIPALITY_REPORT', 'SENSOR_OBSERVATION', 'CAMERA_OBSERVATION', 'HAZARD_MODEL', 'FLOOD_MODEL', 'EMERGENCY_SERVICE_REPORT', 'SIMULATED')"
    )
    op.execute("""
        CREATE TABLE waterways (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(), osm_id VARCHAR(64) NOT NULL UNIQUE,
            name VARCHAR(255), waterway_type VARCHAR(64) NOT NULL,
            geometry GEOMETRY(GEOMETRY, 4326), metadata JSONB,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("CREATE INDEX ix_waterways_geometry ON waterways USING gist (geometry)")
    op.execute("CREATE INDEX ix_waterways_osm_id ON waterways (osm_id)")
    op.execute("CREATE INDEX ix_waterways_waterway_type ON waterways (waterway_type)")
    op.execute("""
        CREATE TABLE routing_nodes (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(), external_id VARCHAR(128) NOT NULL UNIQUE,
            location GEOMETRY(POINT, 4326) NOT NULL, source VARCHAR(64) NOT NULL,
            fetched_at TIMESTAMPTZ NOT NULL, import_version VARCHAR(128) NOT NULL, source_tags JSONB
        )
    """)
    op.execute("CREATE INDEX ix_routing_nodes_location ON routing_nodes USING gist (location)")
    op.execute("CREATE INDEX ix_routing_nodes_external_id ON routing_nodes (external_id)")
    op.execute("""
        CREATE TABLE routing_edges (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(), external_id VARCHAR(160) NOT NULL UNIQUE,
            physical_segment_id VARCHAR(128) NOT NULL, from_node_id VARCHAR(128) NOT NULL REFERENCES routing_nodes(external_id) ON DELETE CASCADE,
            to_node_id VARCHAR(128) NOT NULL REFERENCES routing_nodes(external_id) ON DELETE CASCADE,
            name VARCHAR(255), highway_class VARCHAR(64) NOT NULL, length_m FLOAT NOT NULL,
            speed_kph FLOAT NOT NULL, speed_source VARCHAR(128) NOT NULL, one_way BOOLEAN NOT NULL DEFAULT false,
            bridge BOOLEAN NOT NULL DEFAULT false, geometry GEOMETRY(LINESTRING, 4326) NOT NULL,
            source VARCHAR(64) NOT NULL, fetched_at TIMESTAMPTZ NOT NULL,
            import_version VARCHAR(128) NOT NULL, source_tags JSONB
        )
    """)
    op.execute("CREATE INDEX ix_routing_edges_geometry ON routing_edges USING gist (geometry)")
    op.execute(
        "CREATE INDEX ix_routing_edges_physical_segment_id ON routing_edges (physical_segment_id)"
    )
    op.execute("CREATE INDEX ix_routing_edges_from_node_id ON routing_edges (from_node_id)")
    op.execute("CREATE INDEX ix_routing_edges_to_node_id ON routing_edges (to_node_id)")
    op.execute("""
        CREATE TABLE road_condition_evidence (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(), source_type roadevidencesource NOT NULL,
            road_segment_id VARCHAR(128) NOT NULL, location GEOMETRY(POINT, 4326), condition roadcondition NOT NULL,
            confidence FLOAT, verification_status evidencestatus NOT NULL DEFAULT 'PENDING',
            observed_at TIMESTAMPTZ NOT NULL, expires_at TIMESTAMPTZ NOT NULL, provenance JSONB,
            media_reference VARCHAR(1024), notes TEXT, created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute(
        "CREATE INDEX ix_road_evidence_location ON road_condition_evidence USING gist (location)"
    )
    op.execute(
        "CREATE INDEX ix_road_condition_evidence_road_segment_id ON road_condition_evidence (road_segment_id)"
    )
    op.execute(
        "CREATE INDEX ix_road_condition_evidence_source_type ON road_condition_evidence (source_type)"
    )
    op.execute(
        "CREATE INDEX ix_road_condition_evidence_condition ON road_condition_evidence (condition)"
    )
    op.execute(
        "CREATE INDEX ix_road_condition_evidence_verification_status ON road_condition_evidence (verification_status)"
    )
    op.execute(
        "CREATE INDEX ix_road_condition_evidence_expires_at ON road_condition_evidence (expires_at)"
    )
    op.execute("""
        CREATE TABLE road_risk_states (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(), road_segment_id VARCHAR(128) NOT NULL,
            frame VARCHAR(16) NOT NULL, risk_score FLOAT NOT NULL, risk_level VARCHAR(32) NOT NULL,
            contributing_factors JSONB, confidence FLOAT, provenance JSONB,
            computed_at TIMESTAMPTZ NOT NULL, expires_at TIMESTAMPTZ
        )
    """)
    op.execute(
        "CREATE INDEX ix_road_risk_states_road_segment_id ON road_risk_states (road_segment_id)"
    )
    op.execute("CREATE INDEX ix_road_risk_states_frame ON road_risk_states (frame)")
    op.execute("""
        CREATE TABLE route_requests (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(), mode routingmode NOT NULL,
            origin GEOMETRY(POINT, 4326) NOT NULL, destination GEOMETRY(POINT, 4326) NOT NULL,
            route_geometry GEOMETRY(LINESTRING, 4326), distance_m FLOAT, duration_seconds FLOAT,
            risk_score FLOAT, status VARCHAR(32) NOT NULL, metadata JSONB,
            calculated_at TIMESTAMPTZ NOT NULL, data_freshness JSONB
        )
    """)
    op.execute("CREATE INDEX ix_route_requests_origin ON route_requests USING gist (origin)")
    op.execute("CREATE INDEX ix_route_requests_mode ON route_requests (mode)")
    op.execute(
        "CREATE INDEX ix_route_requests_destination ON route_requests USING gist (destination)"
    )
    op.execute(
        "CREATE INDEX ix_route_requests_geometry ON route_requests USING gist (route_geometry)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS route_requests CASCADE")
    op.execute("DROP TABLE IF EXISTS road_risk_states CASCADE")
    op.execute("DROP TABLE IF EXISTS road_condition_evidence CASCADE")
    op.execute("DROP TABLE IF EXISTS routing_edges CASCADE")
    op.execute("DROP TABLE IF EXISTS routing_nodes CASCADE")
    op.execute("DROP TABLE IF EXISTS waterways CASCADE")
    op.execute("DROP TYPE IF EXISTS roadevidencesource")
    op.execute("DROP TYPE IF EXISTS evidencestatus")
    op.execute("DROP TYPE IF EXISTS roadcondition")
    op.execute("DROP TYPE IF EXISTS routingmode")
