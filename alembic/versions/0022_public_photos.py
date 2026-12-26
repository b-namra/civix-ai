"""Staff choose which report photos the public may see.

Revision ID: 0022_public_photos
Revises: 0021_content_pages
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0022_public_photos"
down_revision: str | None = "0021_content_pages"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # IF NOT EXISTS: on a fresh database 0004 builds media_assets from the current model,
    # which already has these columns.
    op.execute(
        "ALTER TABLE media_assets "
        "ADD COLUMN IF NOT EXISTS shown_publicly BOOLEAN NOT NULL DEFAULT false"
    )
    op.execute(
        "ALTER TABLE media_assets ADD COLUMN IF NOT EXISTS shown_publicly_by UUID "
        "REFERENCES users(id) ON DELETE SET NULL"
    )
    op.execute("ALTER TABLE media_assets ADD COLUMN IF NOT EXISTS shown_publicly_at TIMESTAMPTZ")


def downgrade() -> None:
    op.execute("ALTER TABLE media_assets DROP COLUMN IF EXISTS shown_publicly_at")
    op.execute("ALTER TABLE media_assets DROP COLUMN IF EXISTS shown_publicly_by")
    op.execute("ALTER TABLE media_assets DROP COLUMN IF EXISTS shown_publicly")
