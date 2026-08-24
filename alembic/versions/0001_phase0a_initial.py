"""Frozen Phase 0A schema.

Revision ID: 0001_phase0a_initial
Revises:
Create Date: 2026-08-22

Historical SQL is intentional: later ORM additions must not alter replay of 0001.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0001_phase0a_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")
    op.execute(
        "CREATE TYPE incidentcategory AS ENUM "
        "('POTHOLE','ROAD_DAMAGE','ILLEGAL_DUMPING','WATERLOGGING','ROAD_OBSTRUCTION',"
        "'FALLEN_TREE','LANDSLIDE','FLOOD','CONSTRUCTION_DISRUPTION',"
        "'INFRASTRUCTURE_DAMAGE','OTHER')"
    )
    op.execute(
        "CREATE TYPE incidentstatus AS ENUM "
        "('DETECTED','UNVERIFIED','VERIFIED','ACKNOWLEDGED','ASSIGNED','IN_PROGRESS',"
        "'RESOLVED','REOPENED','DISMISSED')"
    )
    op.execute(
        "CREATE TYPE observationsourcetype AS ENUM "
        "('CITIZEN','MUNICIPAL_OFFICER','CAMERA','SENSOR','GOVERNMENT_API',"
        "'WEATHER_PROVIDER','HYDROLOGY_PROVIDER','SYSTEM')"
    )
    op.execute(
        "CREATE TYPE observationdatatype AS ENUM "
        "('IMAGE','VIDEO','TEXT','SENSOR_READING','API_EVENT')"
    )
    op.execute(
        """
        CREATE TABLE incidents (
            id UUID PRIMARY KEY, canonical_category incidentcategory NOT NULL,
            location GEOMETRY(POINT, 4326), status incidentstatus NOT NULL,
            severity_score DOUBLE PRECISION, impact_score DOUBLE PRECISION,
            priority_score DOUBLE PRECISION, confidence DOUBLE PRECISION,
            first_seen_at TIMESTAMPTZ, last_seen_at TIMESTAMPTZ,
            resolved_at TIMESTAMPTZ, observation_count INTEGER NOT NULL,
            assigned_authority VARCHAR(255),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX ix_incidents_location ON incidents USING gist (location)")
    op.execute("CREATE INDEX ix_incidents_status ON incidents (status)")
    op.execute("CREATE INDEX ix_incidents_canonical_category ON incidents (canonical_category)")
    op.execute(
        """
        CREATE TABLE observations (
            id UUID PRIMARY KEY, source_type observationsourcetype NOT NULL,
            source_provider_id VARCHAR(255), data_type observationdatatype NOT NULL,
            event_category incidentcategory, location GEOMETRY(POINT, 4326),
            observed_at TIMESTAMPTZ, received_at TIMESTAMPTZ,
            media_reference VARCHAR(1024), description TEXT, raw_payload JSONB,
            model_confidence DOUBLE PRECISION, source_confidence DOUBLE PRECISION,
            provenance JSONB, freshness_metadata JSONB,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            incident_id UUID REFERENCES incidents(id) ON DELETE SET NULL
        )
        """
    )
    op.execute("CREATE INDEX ix_observations_location ON observations USING gist (location)")
    op.execute("CREATE INDEX ix_observations_incident_id ON observations (incident_id)")
    op.execute(
        """
        CREATE TABLE incident_events (
            id UUID PRIMARY KEY,
            incident_id UUID NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
            event_type VARCHAR(64) NOT NULL, previous_state VARCHAR(64),
            new_state VARCHAR(64), actor VARCHAR(255),
            timestamp TIMESTAMPTZ NOT NULL DEFAULT now(), metadata JSONB
        )
        """
    )
    op.execute("CREATE INDEX ix_incident_events_incident_id ON incident_events (incident_id)")
    op.execute("CREATE INDEX ix_incident_events_event_type ON incident_events (event_type)")
    op.execute("CREATE INDEX ix_incident_events_timestamp ON incident_events (timestamp)")
    op.execute(
        """
        CREATE TABLE urban_states (
            id UUID PRIMARY KEY, entity_id VARCHAR(255) NOT NULL,
            entity_type VARCHAR(64) NOT NULL, location GEOMETRY(POINT, 4326),
            accessibility_state VARCHAR(64), active_incident_count INTEGER NOT NULL,
            disruption_score DOUBLE PRECISION, hazard_score DOUBLE PRECISION,
            confidence DOUBLE PRECISION, last_updated TIMESTAMPTZ,
            source_freshness JSONB, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX ix_urban_states_location ON urban_states USING gist (location)")
    op.execute("CREATE INDEX ix_urban_states_entity_id ON urban_states (entity_id)")
    op.execute("CREATE INDEX ix_urban_states_entity_type ON urban_states (entity_type)")
    op.execute(
        """
        CREATE TABLE weather_snapshots (
            id UUID PRIMARY KEY, provider VARCHAR(128) NOT NULL,
            upstream_source VARCHAR(255), observed_at TIMESTAMPTZ,
            generated_at TIMESTAMPTZ, fetched_at TIMESTAMPTZ,
            location GEOMETRY(POINT, 4326), forecast_horizon_hours INTEGER,
            values JSONB, units JSONB, confidence DOUBLE PRECISION,
            raw_payload JSONB, freshness JSONB,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_weather_snapshots_location ON weather_snapshots USING gist (location)"
    )
    op.execute("CREATE INDEX ix_weather_snapshots_provider ON weather_snapshots (provider)")
    op.execute(
        """
        CREATE TABLE hydrology_snapshots (
            id UUID PRIMARY KEY, provider VARCHAR(128) NOT NULL,
            upstream_source VARCHAR(255), observed_at TIMESTAMPTZ,
            fetched_at TIMESTAMPTZ, station_id VARCHAR(128), station_name VARCHAR(255),
            location GEOMETRY(POINT, 4326), value DOUBLE PRECISION, unit VARCHAR(64),
            parameter VARCHAR(128), confidence DOUBLE PRECISION, raw_payload JSONB,
            freshness JSONB, created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_hydrology_snapshots_location ON hydrology_snapshots USING gist (location)"
    )
    op.execute("CREATE INDEX ix_hydrology_snapshots_provider ON hydrology_snapshots (provider)")
    op.execute("CREATE INDEX ix_hydrology_snapshots_station_id ON hydrology_snapshots (station_id)")
    op.execute(
        """
        CREATE TABLE hazard_observations (
            id UUID PRIMARY KEY, provider VARCHAR(128) NOT NULL,
            upstream_source VARCHAR(255), observed_at TIMESTAMPTZ,
            fetched_at TIMESTAMPTZ, hazard_type VARCHAR(128), severity VARCHAR(64),
            location GEOMETRY(POINT, 4326), description TEXT, raw_payload JSONB,
            confidence DOUBLE PRECISION, freshness JSONB,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_hazard_observations_location ON hazard_observations USING gist (location)"
    )
    op.execute("CREATE INDEX ix_hazard_observations_provider ON hazard_observations (provider)")
    op.execute(
        "CREATE INDEX ix_hazard_observations_hazard_type ON hazard_observations (hazard_type)"
    )


def downgrade() -> None:
    for table in (
        "hazard_observations",
        "hydrology_snapshots",
        "weather_snapshots",
        "urban_states",
        "incident_events",
        "observations",
        "incidents",
    ):
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
    for enum_name in (
        "observationdatatype",
        "observationsourcetype",
        "incidentstatus",
        "incidentcategory",
    ):
        op.execute(f"DROP TYPE IF EXISTS {enum_name}")
    op.execute("DROP EXTENSION IF EXISTS postgis")
