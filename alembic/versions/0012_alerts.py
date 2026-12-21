"""Alert subscriptions and per-person alerts.

Revision ID: 0012_alerts
Revises: 0011_photo_assessments
Create Date: 2026-12-19

``alert_subscriptions``: saved areas and planned trips people follow.
``user_alerts``: the alerts each person got (the in-app list), with English and
Nepali text from templates. ``alert_cursors``: how far the alert job has read.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0012_alerts"
down_revision: str | None = "0011_photo_assessments"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE alert_subscriptions (
            id UUID PRIMARY KEY,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            kind VARCHAR(8) NOT NULL CHECK (kind IN ('AREA', 'TRIP')),
            name VARCHAR(80) NOT NULL,
            center_lat DOUBLE PRECISION,
            center_lon DOUBLE PRECISION,
            radius_m DOUBLE PRECISION,
            trip_id VARCHAR(64),
            stretch_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
            rain_cells JSONB NOT NULL DEFAULT '[]'::jsonb,
            rain_state JSONB NOT NULL DEFAULT '{}'::jsonb,
            active BOOLEAN NOT NULL DEFAULT TRUE,
            expires_at TIMESTAMP WITH TIME ZONE,
            created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX ix_alert_subscriptions_user_id ON alert_subscriptions (user_id)")
    op.execute("CREATE INDEX ix_alert_subscriptions_trip_id ON alert_subscriptions (trip_id)")
    op.execute(
        "CREATE INDEX ix_alert_subscriptions_stretches"
        " ON alert_subscriptions USING gin (stretch_ids)"
    )
    op.execute(
        """
        CREATE TABLE user_alerts (
            id UUID PRIMARY KEY,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            subscription_id UUID REFERENCES alert_subscriptions(id) ON DELETE SET NULL,
            kind VARCHAR(16) NOT NULL CHECK (kind IN ('ROAD_STATUS', 'RAIN')),
            dedupe_key VARCHAR(160) NOT NULL,
            stretch_id VARCHAR(160),
            status VARCHAR(16),
            source VARCHAR(24) NOT NULL,
            title_en TEXT NOT NULL,
            title_ne TEXT NOT NULL,
            body_en TEXT NOT NULL,
            body_ne TEXT NOT NULL,
            data JSONB NOT NULL DEFAULT '{}'::jsonb,
            delivery VARCHAR(16) NOT NULL CHECK (delivery IN ('DELIVERED', 'RATE_LIMITED')),
            push_status VARCHAR(24),
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            read_at TIMESTAMP WITH TIME ZONE
        )
        """
    )
    op.execute("CREATE INDEX ix_user_alerts_user_created ON user_alerts (user_id, created_at)")
    op.execute(
        "CREATE INDEX ix_user_alerts_user_key ON user_alerts (user_id, dedupe_key, created_at)"
    )
    op.execute(
        """
        CREATE TABLE alert_cursors (
            name VARCHAR(32) PRIMARY KEY,
            position TIMESTAMP WITH TIME ZONE NOT NULL,
            seen JSONB NOT NULL DEFAULT '[]'::jsonb
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE alert_cursors")
    op.execute("DROP TABLE user_alerts")
    op.execute("DROP TABLE alert_subscriptions")
