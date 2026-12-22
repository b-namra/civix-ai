"""Phones registered for push alerts.

Revision ID: 0014_push_devices
Revises: 0013_planned_trips
Create Date: 2026-12-22

``push_devices``: one row per Expo push token, owned by a user. Deleted with the
user, and when Expo says the device is no longer registered.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0014_push_devices"
down_revision: str | None = "0013_planned_trips"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE push_devices (
            id UUID PRIMARY KEY,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            token VARCHAR(255) NOT NULL UNIQUE,
            platform VARCHAR(16) NOT NULL DEFAULT 'unknown'
                CHECK (platform IN ('ios', 'android', 'web', 'unknown')),
            language VARCHAR(2) NOT NULL DEFAULT 'en' CHECK (language IN ('en', 'ne')),
            created_at TIMESTAMPTZ NOT NULL,
            last_seen_at TIMESTAMPTZ NOT NULL,
            last_sent_at TIMESTAMPTZ
        )
        """
    )
    op.execute("CREATE INDEX ix_push_devices_user_id ON push_devices (user_id)")


def downgrade() -> None:
    op.execute("DROP TABLE push_devices")
