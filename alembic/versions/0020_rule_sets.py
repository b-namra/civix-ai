"""Rule sets: the road and alert rule values an administrator changed, by version.

Revision ID: 0020_rule_sets
Revises: 0019_area_alerts
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0020_rule_sets"
down_revision: str | None = "0019_area_alerts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE rule_sets (
            version INTEGER PRIMARY KEY CHECK (version >= 1),
            "values" JSONB NOT NULL,
            reason TEXT NOT NULL,
            created_by UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE rule_sets")
