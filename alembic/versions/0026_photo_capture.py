"""How, when and where a report photo was taken, as recorded by the app.

Adds columns to ``observation_media`` (one row per photo of a report). Every column
is nullable or has a constant default, so existing rows need no rewrite: an existing
photo reads as an ``upload`` with nothing recorded and its time check ``unknown``.
``received_at`` is filled from the report's own received time for existing rows.

Revision ID: 0026_photo_capture
Revises: 0025_ward_access
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0026_photo_capture"
down_revision: str | None = "0025_ward_access"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_COLUMNS = (
    "capture_source VARCHAR(16) NOT NULL DEFAULT 'upload'",
    "captured_at TIMESTAMPTZ",
    "capture_latitude DOUBLE PRECISION",
    "capture_longitude DOUBLE PRECISION",
    "capture_accuracy_m DOUBLE PRECISION",
    "capture_heading DOUBLE PRECISION",
    "received_at TIMESTAMPTZ",
    "capture_time_check VARCHAR(16) NOT NULL DEFAULT 'unknown'",
    "capture_distance_m DOUBLE PRECISION",
    "capture_far_from_pin BOOLEAN NOT NULL DEFAULT false",
    "capture_road_name VARCHAR(255)",
    "capture_ward_id UUID REFERENCES wards(id) ON DELETE SET NULL",
)

_CHECKS = {
    "ck_observation_media_capture_source": "capture_source IN ('in_app', 'upload')",
    "ck_observation_media_capture_time_check": (
        "capture_time_check IN ('ok', 'sent_later', 'mismatch', 'unknown')"
    ),
    "ck_observation_media_capture_position": (
        "(capture_latitude IS NULL) = (capture_longitude IS NULL)"
        " AND (capture_latitude IS NULL OR capture_latitude BETWEEN -90 AND 90)"
        " AND (capture_longitude IS NULL OR capture_longitude BETWEEN -180 AND 180)"
    ),
    "ck_observation_media_capture_accuracy": (
        "capture_accuracy_m IS NULL OR (capture_accuracy_m > 0 AND capture_accuracy_m <= 100000)"
    ),
    "ck_observation_media_capture_heading": (
        "capture_heading IS NULL OR (capture_heading >= 0 AND capture_heading < 360)"
    ),
}


def upgrade() -> None:
    for column in _COLUMNS:
        op.execute(f"ALTER TABLE observation_media ADD COLUMN IF NOT EXISTS {column}")
    for name, check in _CHECKS.items():
        op.execute(f"ALTER TABLE observation_media DROP CONSTRAINT IF EXISTS {name}")
        op.execute(f"ALTER TABLE observation_media ADD CONSTRAINT {name} CHECK ({check})")
    op.execute(
        """
        UPDATE observation_media m SET received_at = o.received_at
        FROM observations o
        WHERE o.id = m.observation_id AND m.received_at IS NULL
        """
    )


def downgrade() -> None:
    for name in _CHECKS:
        op.execute(f"ALTER TABLE observation_media DROP CONSTRAINT IF EXISTS {name}")
    for column in reversed(_COLUMNS):
        op.execute(f"ALTER TABLE observation_media DROP COLUMN IF EXISTS {column.split()[0]}")
