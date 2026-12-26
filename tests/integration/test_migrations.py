"""Integration test verifying the Phase 0A schema after migration.

Skipped automatically when ``DATABASE_URL`` is not configured. Assumes
``alembic upgrade head`` has already been applied to the target database.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text

pytestmark = pytest.mark.usefixtures("db_engine")

EXPECTED_TABLES = {
    "places",
    "observations",
    "incidents",
    "incident_events",
    "urban_states",
    "weather_snapshots",
    "hydrology_snapshots",
    "hazard_observations",
    "routing_nodes",
    "routing_edges",
    "routing_imports",
    "official_credentials",
    "official_sessions",
    "road_updates",
    "road_update_events",
    "road_evidence_items",
    "road_assessments",
    "road_stretch_risk",
    "waterways",
    "road_condition_evidence",
    "road_risk_states",
    "route_requests",
    "municipalities",
    "wards",
    "staff_wards",
    "users",
    "media_assets",
    "incident_observations",
    "incident_reviews",
    "public_visibility_decisions",
    "alerts",
    "road_states",
    "routing_actions",
    "urban_state_snapshots",
    "provider_health",
    "domain_events",
    "audit_log",
    "user_preferences",
    "saved_places",
    "road_clearances",
    "area_alerts",
    "rule_sets",
    "content_page_versions",
}


async def test_all_phase0a_tables_exist(db_engine: object) -> None:  # type: ignore[valid-type]
    engine = db_engine  # type: ignore[assignment]
    async with engine.connect() as conn:
        result = await conn.execute(
            text("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")
        )
        tables = {row[0] for row in result.fetchall()}

    missing = EXPECTED_TABLES - tables
    assert not missing, f"Missing tables after migration: {sorted(missing)}"


async def test_geometry_columns_use_postgis(db_engine: object) -> None:  # type: ignore[valid-type]
    engine = db_engine  # type: ignore[assignment]
    async with engine.connect() as conn:
        result = await conn.execute(
            text("SELECT f_geometry_column FROM geometry_columns WHERE f_table_name = 'incidents'")
        )
        columns = {row[0] for row in result.fetchall()}
    assert "location" in columns


async def test_alembic_version_is_recorded(db_engine: object) -> None:  # type: ignore[valid-type]
    engine = db_engine  # type: ignore[assignment]
    async with engine.connect() as conn:
        result = await conn.execute(text("SELECT version_num FROM alembic_version"))
        version = result.scalar_one_or_none()
    assert version is not None
    assert version == "0028_suggested_priority"
