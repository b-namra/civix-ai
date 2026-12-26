"""Nepali names for municipalities and wards.

Revision ID: 0023_place_names_ne
Revises: 0022_public_photos
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0023_place_names_ne"
down_revision: str | None = "0022_public_photos"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # IF NOT EXISTS: on a fresh database 0004 builds both tables from the current models,
    # which already have the column.
    op.execute("ALTER TABLE municipalities ADD COLUMN IF NOT EXISTS name_ne VARCHAR(255)")
    op.execute("ALTER TABLE wards ADD COLUMN IF NOT EXISTS name_ne VARCHAR(255)")


def downgrade() -> None:
    op.execute("ALTER TABLE wards DROP COLUMN IF EXISTS name_ne")
    op.execute("ALTER TABLE municipalities DROP COLUMN IF EXISTS name_ne")
