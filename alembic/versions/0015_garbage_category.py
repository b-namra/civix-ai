"""Add GARBAGE to the incident categories, for the six report categories.

Revision ID: 0015_garbage_category
Revises: 0014_push_devices
Create Date: 2026-12-22

Citizens and the photo classifier now use six report categories
(``app/domain/report_categories.py``). Five of them already had an incident
category; ``garbage`` (uncollected household waste) is new. Existing rows are not
touched: every older category maps to one of the six when it is read.

Postgres can't drop an enum value, so the downgrade leaves ``GARBAGE`` in the type;
it does nothing if no row uses it.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0015_garbage_category"
down_revision: str | None = "0014_push_devices"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TYPE incidentcategory ADD VALUE IF NOT EXISTS 'GARBAGE'")


def downgrade() -> None:
    # Enum values can't be removed in Postgres. Refuse if any column still holds it.
    op.execute(
        """
        DO $$
        DECLARE col record; found boolean;
        BEGIN
            FOR col IN SELECT table_name, column_name FROM information_schema.columns
                       WHERE udt_name = 'incidentcategory' AND table_schema = current_schema()
            LOOP
                EXECUTE format('SELECT EXISTS (SELECT 1 FROM %I WHERE %I = ''GARBAGE'')',
                               col.table_name, col.column_name) INTO found;
                IF found THEN
                    RAISE EXCEPTION '%.% uses GARBAGE: recategorise it before downgrading',
                        col.table_name, col.column_name;
                END IF;
            END LOOP;
        END $$;
        """
    )
