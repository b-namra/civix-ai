"""Report updates: a reporter can be told what became of their report.

Revision ID: 0017_report_updates
Revises: 0016_citizen_account
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0017_report_updates"
down_revision: str | None = "0016_citizen_account"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE user_alerts DROP CONSTRAINT user_alerts_kind_check")
    op.execute(
        "ALTER TABLE user_alerts ADD CONSTRAINT user_alerts_kind_check "
        "CHECK (kind IN ('ROAD_STATUS', 'RAIN', 'REPORT_UPDATE'))"
    )


def downgrade() -> None:
    op.execute("DELETE FROM user_alerts WHERE kind = 'REPORT_UPDATE'")
    op.execute("ALTER TABLE user_alerts DROP CONSTRAINT user_alerts_kind_check")
    op.execute(
        "ALTER TABLE user_alerts ADD CONSTRAINT user_alerts_kind_check "
        "CHECK (kind IN ('ROAD_STATUS', 'RAIN'))"
    )
