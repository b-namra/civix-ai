"""Canonical Civix core: tenancy, evidence, review, visibility and workflows.

Revision ID: 0004_canonical_civix_core
Revises: 0003_phase2_flood_routing
Create Date: 2026-08-24
"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy.engine import Connection

from alembic import op
from app.domain import core_models  # noqa: F401
from app.domain.base import Base

revision: str = "0004_canonical_civix_core"
down_revision: str | None = "0003_phase2_flood_routing"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NEW_TABLES = [
    "municipalities",
    "wards",
    "users",
    "media_assets",
    "observation_media",
    "incident_observations",
    "ai_analyses",
    "incident_reviews",
    "public_visibility_decisions",
    "review_policies",
    "alerts",
    "road_states",
    "routing_actions",
    "domain_events",
    "urban_state_snapshots",
    "heatmap_cells",
    "provider_health",
    "notification_subscriptions",
    "notifications",
    "audit_log",
]


def _create_new_tables(connection: Connection) -> None:
    Base.metadata.create_all(
        connection,
        tables=[Base.metadata.tables[name] for name in NEW_TABLES],
        checkfirst=True,
    )


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")
    op.execute("ALTER TYPE incidentcategory ADD VALUE IF NOT EXISTS 'SINKHOLE'")
    op.execute("ALTER TYPE incidentcategory ADD VALUE IF NOT EXISTS 'UTILITY_DISRUPTION'")
    op.execute(
        "DO $$ BEGIN CREATE TYPE observationverificationstate AS ENUM "
        "('UNREVIEWED','VALID','INVALID','DUPLICATE'); EXCEPTION WHEN duplicate_object "
        "THEN NULL; END $$"
    )
    op.execute(
        "DO $$ BEGIN CREATE TYPE publicverificationstate AS ENUM "
        "('UNVERIFIED','PROVISIONAL','HUMAN_VERIFIED','RESOLUTION_PENDING',"
        "'RESOLUTION_VERIFIED'); EXCEPTION WHEN duplicate_object THEN NULL; END $$"
    )

    _create_new_tables(op.get_bind())

    op.execute("ALTER TABLE observations ADD COLUMN municipality_id UUID")
    op.execute("ALTER TABLE observations ADD COLUMN submitting_user_id UUID")
    op.execute("ALTER TABLE observations ADD COLUMN submitter_category incidentcategory")
    op.execute("ALTER TABLE observations ADD COLUMN ai_category incidentcategory")
    op.execute("ALTER TABLE observations ADD COLUMN source_quality DOUBLE PRECISION")
    op.execute(
        "ALTER TABLE observations ADD COLUMN verification_state observationverificationstate "
        "NOT NULL DEFAULT 'UNREVIEWED'"
    )
    op.execute(
        "ALTER TABLE observations ADD CONSTRAINT fk_observations_municipality "
        "FOREIGN KEY (municipality_id) REFERENCES municipalities(id) ON DELETE RESTRICT"
    )
    op.execute(
        "ALTER TABLE observations ADD CONSTRAINT fk_observations_submitting_user "
        "FOREIGN KEY (submitting_user_id) REFERENCES users(id) ON DELETE SET NULL"
    )
    op.execute("CREATE INDEX ix_observations_municipality_id ON observations (municipality_id)")
    op.execute(
        "CREATE INDEX ix_observations_submitting_user_id ON observations (submitting_user_id)"
    )

    op.execute("ALTER TABLE incidents ADD COLUMN municipality_id UUID")
    op.execute("ALTER TABLE incidents ADD COLUMN subtype VARCHAR(128)")
    op.execute("ALTER TABLE incidents ADD COLUMN visual_severity DOUBLE PRECISION")
    op.execute("ALTER TABLE incidents ADD COLUMN recurrence_score DOUBLE PRECISION")
    op.execute("ALTER TABLE incidents ADD COLUMN road_segment_id UUID")
    op.execute("ALTER TABLE incidents ADD COLUMN ward_id UUID")
    op.execute(
        "ALTER TABLE incidents ADD COLUMN public_visibility_status publicvisibilitystate "
        "NOT NULL DEFAULT 'PRIVATE_REVIEW'"
    )
    op.execute(
        "ALTER TABLE incidents ADD COLUMN public_verification_status publicverificationstate "
        "NOT NULL DEFAULT 'UNVERIFIED'"
    )
    op.execute("ALTER TABLE incidents ADD COLUMN operational_status VARCHAR(64)")
    op.execute("ALTER TABLE incidents ADD COLUMN assigned_entity VARCHAR(255)")
    op.execute(
        "ALTER TABLE incidents ADD CONSTRAINT fk_incidents_municipality "
        "FOREIGN KEY (municipality_id) REFERENCES municipalities(id) ON DELETE RESTRICT"
    )
    op.execute(
        "ALTER TABLE incidents ADD CONSTRAINT fk_incidents_road_segment "
        "FOREIGN KEY (road_segment_id) REFERENCES road_segments(id) ON DELETE SET NULL"
    )
    op.execute(
        "ALTER TABLE incidents ADD CONSTRAINT fk_incidents_ward "
        "FOREIGN KEY (ward_id) REFERENCES wards(id) ON DELETE SET NULL"
    )
    op.execute("CREATE INDEX ix_incidents_municipality_id ON incidents (municipality_id)")
    op.execute("CREATE INDEX ix_incidents_road_segment_id ON incidents (road_segment_id)")
    op.execute("CREATE INDEX ix_incidents_ward_id ON incidents (ward_id)")
    op.execute(
        "CREATE INDEX ix_incidents_public_visibility_status ON incidents (public_visibility_status)"
    )

    op.execute("ALTER TABLE incident_events ADD COLUMN actor_user_id UUID")
    op.execute("ALTER TABLE incident_events ADD COLUMN explanation TEXT")
    op.execute(
        "ALTER TABLE incident_events ADD CONSTRAINT fk_incident_events_actor_user "
        "FOREIGN KEY (actor_user_id) REFERENCES users(id) ON DELETE SET NULL"
    )
    op.execute("CREATE INDEX ix_incident_events_actor_user_id ON incident_events (actor_user_id)")

    # Preserve the old direct foreign key as a compatibility read model while
    # making the new many-to-many evidence relation canonical.
    op.execute(
        "INSERT INTO incident_observations "
        "(incident_id, observation_id, fusion_decision, score_version, explanation) "
        "SELECT incident_id, id, 'SAME_INCIDENT', 'legacy-backfill-v1', "
        "jsonb_build_object('source', 'observations.incident_id') "
        "FROM observations WHERE incident_id IS NOT NULL ON CONFLICT DO NOTHING"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE incident_events DROP COLUMN IF EXISTS explanation")
    op.execute("ALTER TABLE incident_events DROP COLUMN IF EXISTS actor_user_id")

    for column in [
        "assigned_entity",
        "operational_status",
        "public_verification_status",
        "public_visibility_status",
        "ward_id",
        "road_segment_id",
        "recurrence_score",
        "visual_severity",
        "subtype",
        "municipality_id",
    ]:
        op.execute(f"ALTER TABLE incidents DROP COLUMN IF EXISTS {column}")

    for column in [
        "verification_state",
        "source_quality",
        "ai_category",
        "submitter_category",
        "submitting_user_id",
        "municipality_id",
    ]:
        op.execute(f"ALTER TABLE observations DROP COLUMN IF EXISTS {column}")

    for table in reversed(NEW_TABLES):
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")

    for enum_name in [
        "publicverificationstate",
        "observationverificationstate",
        "heatmaptype",
        "roadoperationalstate",
        "approvalstate",
        "reviewrequirement",
        "reviewdecision",
        "evidencekind",
        "fusiondecision",
        "publicvisibilitystate",
        "userrole",
    ]:
        op.execute(f"DROP TYPE IF EXISTS {enum_name}")
