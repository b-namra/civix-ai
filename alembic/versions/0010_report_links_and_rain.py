"""Citizen reports linked to roads, and live rain per valley grid cell.

Revision ID: 0010_report_links_and_rain
Revises: 0009_evidence_abuse_and_risk
Create Date: 2026-12-19

* ``observations`` gains ``road_stretch_id`` and ``road_snap_m``: the road a
  citizen's GPS report was linked to, and how far away it was. NULL means no
  road was within range.
* ``road_evidence_items`` gains ``observation_id``: the observation a road
  report came from.
* ``rain_cell_totals``: rain accumulated over each valley grid cell, written by
  the rain-ingest job. ``rain_feed_status``: whether the last fetch worked.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0010_report_links_and_rain"
down_revision: str | None = "0009_evidence_abuse_and_risk"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE observations "
        "ADD COLUMN road_stretch_id VARCHAR(128), ADD COLUMN road_snap_m DOUBLE PRECISION"
    )
    op.execute("CREATE INDEX ix_observations_road_stretch_id ON observations (road_stretch_id)")
    op.execute("ALTER TABLE road_evidence_items ADD COLUMN observation_id UUID")
    op.execute(
        "CREATE INDEX ix_road_evidence_items_observation_id ON road_evidence_items (observation_id)"
    )
    op.execute(
        """
        CREATE TABLE rain_cell_totals (
            cell_id VARCHAR(32) PRIMARY KEY,
            latitude DOUBLE PRECISION NOT NULL,
            longitude DOUBLE PRECISION NOT NULL,
            mm_short DOUBLE PRECISION NOT NULL CHECK (mm_short >= 0),
            mm_long DOUBLE PRECISION NOT NULL CHECK (mm_long >= 0),
            window_end TIMESTAMP WITH TIME ZONE NOT NULL,
            fetched_at TIMESTAMP WITH TIME ZONE NOT NULL,
            source VARCHAR(64) NOT NULL
        )
        """
    )
    op.execute(
        """
        CREATE TABLE rain_feed_status (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            ok BOOLEAN NOT NULL,
            checked_at TIMESTAMP WITH TIME ZONE NOT NULL,
            last_success_at TIMESTAMP WITH TIME ZONE,
            error TEXT,
            source VARCHAR(64) NOT NULL
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE rain_feed_status")
    op.execute("DROP TABLE rain_cell_totals")
    op.execute("DROP INDEX IF EXISTS ix_road_evidence_items_observation_id")
    op.execute("ALTER TABLE road_evidence_items DROP COLUMN observation_id")
    op.execute("DROP INDEX IF EXISTS ix_observations_road_stretch_id")
    op.execute("ALTER TABLE observations DROP COLUMN road_snap_m, DROP COLUMN road_stretch_id")
