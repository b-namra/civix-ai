"""Suggested severity and priority, by visible rules, kept apart from the staff values.

``severity_score`` and ``priority_score`` stay as they are (staff set them, and
service targets, alert drafts and the public pages read them). The suggestion lives in
its own columns, which only the staff queue's sorting and "Why this priority?" read.
All nullable, so no table is rewritten; the job fills them in.

Revision ID: 0028_suggested_priority
Revises: 0027_incident_wards
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0028_suggested_priority"
down_revision: str | None = "0027_incident_wards"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_COLUMNS = (
    "suggested_severity DOUBLE PRECISION",
    "suggested_priority DOUBLE PRECISION",
    "suggestion JSONB",
    "suggestion_at TIMESTAMPTZ",
)


def upgrade() -> None:
    for column in _COLUMNS:
        op.execute(f"ALTER TABLE incidents ADD COLUMN IF NOT EXISTS {column}")
    op.execute("ALTER TABLE incidents DROP CONSTRAINT IF EXISTS ck_incidents_suggested_range")
    op.execute(
        "ALTER TABLE incidents ADD CONSTRAINT ck_incidents_suggested_range CHECK ("
        "(suggested_severity IS NULL OR suggested_severity BETWEEN 0 AND 1)"
        " AND (suggested_priority IS NULL OR suggested_priority BETWEEN 0 AND 1))"
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_incidents_suggestion_at ON incidents (suggestion_at)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_incidents_suggestion_at")
    op.execute("ALTER TABLE incidents DROP CONSTRAINT IF EXISTS ck_incidents_suggested_range")
    for column in reversed(_COLUMNS):
        op.execute(f"ALTER TABLE incidents DROP COLUMN IF EXISTS {column.split()[0]}")
