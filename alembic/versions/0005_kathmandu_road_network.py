"""Kathmandu road network: per-vehicle access, way IDs and import records.

Revision ID: 0005_kathmandu_road_network
Revises: 0004_canonical_civix_core
Create Date: 2026-12-17

Each ``routing_edges`` row is now one direction of a junction-to-junction
stretch. ``physical_segment_id`` is the stretch ID shared by both directions,
and ``osm_way_ids`` keeps every OSM way the stretch was built from.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0005_kathmandu_road_network"
down_revision: str | None = "0004_canonical_civix_core"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE routing_edges ADD COLUMN layer INTEGER NOT NULL DEFAULT 0")
    for mode in ("car", "motorcycle", "foot"):
        op.execute(
            f"ALTER TABLE routing_edges ADD COLUMN access_{mode} VARCHAR(8) "
            "NOT NULL DEFAULT 'unknown'"
        )
        op.execute(
            f"ALTER TABLE routing_edges ADD CONSTRAINT ck_routing_edges_access_{mode} "
            f"CHECK (access_{mode} IN ('yes', 'no', 'unknown'))"
        )
    op.execute("ALTER TABLE routing_edges ADD COLUMN speed_motorcycle_kph DOUBLE PRECISION")
    op.execute("ALTER TABLE routing_edges ADD COLUMN speed_foot_kph DOUBLE PRECISION")
    op.execute("ALTER TABLE routing_edges ADD COLUMN osm_way_ids JSONB")
    op.execute(
        """
        CREATE TABLE routing_imports (
            id UUID PRIMARY KEY,
            import_version VARCHAR(128) NOT NULL UNIQUE,
            source VARCHAR(64) NOT NULL DEFAULT 'OpenStreetMap',
            source_file VARCHAR(512),
            osm_base TIMESTAMP WITH TIME ZONE,
            bounds JSONB NOT NULL,
            counts JSONB NOT NULL,
            imported_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX ix_routing_imports_imported_at ON routing_imports (imported_at)")


def downgrade() -> None:
    op.execute("DROP TABLE routing_imports")
    for column in (
        "osm_way_ids",
        "speed_foot_kph",
        "speed_motorcycle_kph",
        "access_foot",
        "access_motorcycle",
        "access_car",
        "layer",
    ):
        op.execute(f"ALTER TABLE routing_edges DROP COLUMN {column}")
