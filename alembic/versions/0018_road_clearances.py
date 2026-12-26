"""Road clearances: staff checked a road and marked it clear, until an expiry.

Revision ID: 0018_road_clearances
Revises: 0017_report_updates
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0018_road_clearances"
down_revision: str | None = "0017_report_updates"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE road_clearances (
            id UUID PRIMARY KEY,
            municipality_id UUID REFERENCES municipalities(id) ON DELETE RESTRICT,
            road_stretch_id VARCHAR(128) NOT NULL,
            reason TEXT NOT NULL CHECK (length(btrim(reason)) >= 5),
            checked_at TIMESTAMPTZ NOT NULL,
            expires_at TIMESTAMPTZ NOT NULL,
            created_by UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            ended_at TIMESTAMPTZ,
            ended_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            end_reason TEXT,
            CHECK (expires_at > checked_at),
            CHECK ((ended_at IS NULL) = (ended_by IS NULL))
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_road_clearances_stretch_expiry "
        "ON road_clearances (road_stretch_id, expires_at)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE road_clearances")
