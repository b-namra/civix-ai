"""Help and about content served from the API, edited by administrators, by version.

Revision ID: 0021_content_pages
Revises: 0020_rule_sets
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0021_content_pages"
down_revision: str | None = "0020_rule_sets"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE content_page_versions (
            key VARCHAR(32) NOT NULL,
            version INTEGER NOT NULL CHECK (version >= 1),
            body JSONB NOT NULL,
            reason TEXT,
            created_by UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (key, version)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE content_page_versions")
