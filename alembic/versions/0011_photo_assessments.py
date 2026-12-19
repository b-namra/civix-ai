"""Photo AI results for report photos.

Revision ID: 0011_photo_assessments
Revises: 0010_report_links_and_rain
Create Date: 2026-12-19

``photo_assessments``: one row per report photo the worker looked at, with the
detected classes, boxes, confidences and the model version. No model, image or
dataset is stored in the database or the repository.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0011_photo_assessments"
down_revision: str | None = "0010_report_links_and_rain"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE photo_assessments (
            media_asset_id UUID PRIMARY KEY REFERENCES media_assets(id) ON DELETE CASCADE,
            observation_id UUID NOT NULL REFERENCES observations(id) ON DELETE CASCADE,
            status VARCHAR(16) NOT NULL CHECK (status IN ('ASSESSED', 'FAILED')),
            model_version VARCHAR(128),
            detections JSONB NOT NULL DEFAULT '[]'::jsonb,
            road_condition VARCHAR(32),
            error TEXT,
            assessed_at TIMESTAMP WITH TIME ZONE NOT NULL
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_photo_assessments_observation_id ON photo_assessments (observation_id)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE photo_assessments")
