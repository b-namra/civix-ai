"""Road evidence: reports, photo-model results, assessments with reasons, and the risk table.

Revision ID: 0008_road_evidence
Revises: 0007_place_search
Create Date: 2026-12-19

* ``road_evidence_items``: citizen reports and photo-model results. A NULL
  ``reporter_user_id`` means the request was anonymous; such rows are kept but
  never counted. Rows are never updated or deleted.
* ``road_assessments``: every status the rules reached for a stretch, with the
  reasons as JSON, so a past decision can always be explained.
* ``road_stretch_risk``: ``(road_stretch_id, risk, confidence, assessed)`` loaded
  from a file or another system. The app holds no model code.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0008_road_evidence"
down_revision: str | None = "0007_place_search"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE road_evidence_items (
            id UUID PRIMARY KEY,
            road_stretch_id VARCHAR(128) NOT NULL,
            kind VARCHAR(32) NOT NULL,
            condition VARCHAR(32) NOT NULL,
            reporter_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            confidence DOUBLE PRECISION,
            observed_at TIMESTAMP WITH TIME ZONE NOT NULL,
            media_reference VARCHAR(1024),
            notes TEXT,
            created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
            CONSTRAINT ck_road_evidence_kind CHECK (kind IN ('CITIZEN_REPORT', 'PHOTO_MODEL')),
            CONSTRAINT ck_road_evidence_condition CHECK (
                condition IN ('PASSABLE', 'SHALLOW', 'DIFFICULT', 'DANGEROUS', 'IMPASSABLE')
            ),
            CONSTRAINT ck_road_evidence_confidence CHECK (
                confidence IS NULL OR (confidence >= 0 AND confidence <= 1)
            )
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_road_evidence_items_road_stretch_id "
        "ON road_evidence_items (road_stretch_id)"
    )
    op.execute(
        "CREATE INDEX ix_road_evidence_items_stretch_time "
        "ON road_evidence_items (road_stretch_id, observed_at)"
    )
    op.execute(
        """
        CREATE TABLE road_assessments (
            id UUID PRIMARY KEY,
            road_stretch_id VARCHAR(128) NOT NULL,
            status VARCHAR(32) NOT NULL,
            confidence DOUBLE PRECISION NOT NULL,
            reasons JSONB NOT NULL,
            inputs JSONB NOT NULL,
            computed_at TIMESTAMP WITH TIME ZONE NOT NULL,
            CONSTRAINT ck_road_assessments_status CHECK (
                status IN ('CLOSED', 'LIKELY_BLOCKED', 'CAUTION', 'OPEN', 'UNKNOWN')
            ),
            CONSTRAINT ck_road_assessments_confidence CHECK (confidence >= 0 AND confidence <= 1)
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_road_assessments_stretch_time "
        "ON road_assessments (road_stretch_id, computed_at)"
    )
    op.execute(
        """
        CREATE TABLE road_stretch_risk (
            road_stretch_id VARCHAR(128) NOT NULL,
            assessed TIMESTAMP WITH TIME ZONE NOT NULL,
            risk DOUBLE PRECISION NOT NULL,
            confidence DOUBLE PRECISION NOT NULL,
            source VARCHAR(255),
            PRIMARY KEY (road_stretch_id, assessed),
            CONSTRAINT ck_road_stretch_risk_risk CHECK (risk >= 0 AND risk <= 1),
            CONSTRAINT ck_road_stretch_risk_confidence CHECK (confidence >= 0 AND confidence <= 1)
        )
        """
    )
    op.execute(
        """
        CREATE FUNCTION road_evidence_items_guard() RETURNS trigger AS $$
        BEGIN
            -- Append-only, except that erasing a user may blank who reported.
            IF TG_OP = 'UPDATE' AND NEW.reporter_user_id IS NULL
               AND (to_jsonb(NEW) - 'reporter_user_id') = (to_jsonb(OLD) - 'reporter_user_id') THEN
                RETURN NEW;
            END IF;
            RAISE EXCEPTION 'road_evidence_items rows are append-only';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        "CREATE TRIGGER road_evidence_items_no_change BEFORE UPDATE OR DELETE "
        "ON road_evidence_items FOR EACH ROW EXECUTE FUNCTION road_evidence_items_guard()"
    )
    op.execute(
        """
        CREATE FUNCTION road_assessments_guard() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'road_assessments rows are append-only';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        "CREATE TRIGGER road_assessments_no_change BEFORE UPDATE OR DELETE "
        "ON road_assessments FOR EACH ROW EXECUTE FUNCTION road_assessments_guard()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS road_assessments_no_change ON road_assessments")
    op.execute("DROP FUNCTION IF EXISTS road_assessments_guard()")
    op.execute("DROP TRIGGER IF EXISTS road_evidence_items_no_change ON road_evidence_items")
    op.execute("DROP FUNCTION IF EXISTS road_evidence_items_guard()")
    op.execute("DROP TABLE road_stretch_risk")
    op.execute("DROP TABLE road_assessments")
    op.execute("DROP TABLE road_evidence_items")
