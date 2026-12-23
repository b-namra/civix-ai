"""Official area alerts: English and Nepali text for a drawn area, a ward or a radius.

Revision ID: 0019_area_alerts
Revises: 0018_road_clearances
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0019_area_alerts"
down_revision: str | None = "0018_road_clearances"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE area_alerts (
            id UUID PRIMARY KEY,
            municipality_id UUID REFERENCES municipalities(id) ON DELETE RESTRICT,
            incident_id UUID REFERENCES incidents(id) ON DELETE SET NULL,
            area_kind VARCHAR(8) NOT NULL CHECK (area_kind IN ('POLYGON', 'WARD', 'RADIUS')),
            area_name VARCHAR(160) NOT NULL,
            ward_id UUID REFERENCES wards(id) ON DELETE SET NULL,
            center_lat DOUBLE PRECISION,
            center_lon DOUBLE PRECISION,
            radius_m DOUBLE PRECISION,
            geometry geometry(GEOMETRY, 4326) NOT NULL,
            headline_en VARCHAR(160) NOT NULL,
            headline_ne VARCHAR(160) NOT NULL,
            body_en TEXT NOT NULL,
            body_ne TEXT NOT NULL,
            category VARCHAR(16) NOT NULL,
            severity VARCHAR(16) NOT NULL,
            urgency VARCHAR(16) NOT NULL,
            status VARCHAR(16) NOT NULL
                CHECK (status IN ('DRAFT', 'SCHEDULED', 'SENT', 'ENDED', 'CANCELLED')),
            send_at TIMESTAMPTZ,
            expires_at TIMESTAMPTZ NOT NULL,
            sent_at TIMESTAMPTZ,
            ended_at TIMESTAMPTZ,
            end_reason TEXT,
            version INTEGER NOT NULL DEFAULT 1,
            delivery JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_by UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            updated_by UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CHECK (status <> 'SCHEDULED' OR send_at IS NOT NULL)
        )
        """
    )
    op.execute("CREATE INDEX ix_area_alerts_status_send ON area_alerts (status, send_at)")
    op.execute("CREATE INDEX ix_area_alerts_geometry ON area_alerts USING gist (geometry)")
    op.execute("ALTER TABLE user_alerts DROP CONSTRAINT user_alerts_kind_check")
    op.execute(
        "ALTER TABLE user_alerts ADD CONSTRAINT user_alerts_kind_check "
        "CHECK (kind IN ('ROAD_STATUS', 'RAIN', 'REPORT_UPDATE', 'OFFICIAL'))"
    )


def downgrade() -> None:
    op.execute("DELETE FROM user_alerts WHERE kind = 'OFFICIAL'")
    op.execute("ALTER TABLE user_alerts DROP CONSTRAINT user_alerts_kind_check")
    op.execute(
        "ALTER TABLE user_alerts ADD CONSTRAINT user_alerts_kind_check "
        "CHECK (kind IN ('ROAD_STATUS', 'RAIN', 'REPORT_UPDATE'))"
    )
    op.execute("DROP TABLE area_alerts")
