"""Planned trips people follow: a usual departure time instead of a live trip.

Revision ID: 0013_planned_trips
Revises: 0012_alerts
Create Date: 2026-12-22

``alert_subscriptions.kind`` may now be PLANNED, with the trip in ``plan`` (origin,
destination, vehicle, usual departure, weekdays, window and the normal route's time).
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0013_planned_trips"
down_revision: str | None = "0012_alerts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE alert_subscriptions ADD COLUMN plan JSONB")
    op.execute("ALTER TABLE alert_subscriptions DROP CONSTRAINT alert_subscriptions_kind_check")
    op.execute(
        "ALTER TABLE alert_subscriptions ADD CONSTRAINT alert_subscriptions_kind_check "
        "CHECK (kind IN ('AREA', 'TRIP', 'PLANNED'))"
    )
    op.execute(
        "ALTER TABLE alert_subscriptions ADD CONSTRAINT alert_subscriptions_plan_check "
        "CHECK ((kind = 'PLANNED') = (plan IS NOT NULL))"
    )


def downgrade() -> None:
    op.execute("DELETE FROM alert_subscriptions WHERE kind = 'PLANNED'")
    op.execute("ALTER TABLE alert_subscriptions DROP CONSTRAINT alert_subscriptions_plan_check")
    op.execute("ALTER TABLE alert_subscriptions DROP CONSTRAINT alert_subscriptions_kind_check")
    op.execute(
        "ALTER TABLE alert_subscriptions ADD CONSTRAINT alert_subscriptions_kind_check "
        "CHECK (kind IN ('AREA', 'TRIP'))"
    )
    op.execute("ALTER TABLE alert_subscriptions DROP COLUMN plan")
