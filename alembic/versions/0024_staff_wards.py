"""Staff accounts limited to some wards.

Revision ID: 0024_staff_wards
Revises: 0023_place_names_ne
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0024_staff_wards"
down_revision: str | None = "0023_place_names_ne"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS staff_wards (
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            ward_id UUID NOT NULL REFERENCES wards(id) ON DELETE CASCADE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (user_id, ward_id)
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_staff_wards_ward ON staff_wards (ward_id)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS staff_wards")
