"""One login for the whole API, road evidence, assessments and the risk table.

Revision ID: 0008_trust_backend
Revises: 0007_place_search
Create Date: 2026-12-18

* ``official_credentials`` / ``official_sessions`` become ``account_credentials``
  / ``account_sessions``: officials, citizens and the mobile app share one
  login. Sessions get a ``client`` column (``WEB`` or ``MOBILE``).
* ``road_evidence``: every report, photo-model result and official closure the
  evidence service has seen, with a server-set ``trust`` level.
* ``road_assessments``: append-only verdicts (status, confidence, reasons).
* ``road_stretch_risk``: passability risk per stretch, loaded from a file made
  outside the app.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0008_trust_backend"
down_revision: str | None = "0007_place_search"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

KINDS = "'OFFICIAL_CLOSURE', 'CITIZEN_REPORT', 'PHOTO_MODEL'"
TRUST = "'OFFICIAL', 'SIGNED_IN', 'ANONYMOUS', 'MODEL'"
CONDITIONS = "'PASSABLE', 'SHALLOW', 'DIFFICULT', 'DANGEROUS', 'IMPASSABLE'"
STATUSES = "'CLOSED', 'IMPASSABLE', 'CAUTION', 'OPEN', 'UNKNOWN'"


def upgrade() -> None:
    op.execute("ALTER TABLE official_credentials RENAME TO account_credentials")
    op.execute(
        "ALTER TABLE account_credentials RENAME CONSTRAINT "
        "ck_official_credentials_username TO ck_account_credentials_username"
    )
    op.execute("ALTER TABLE official_sessions RENAME TO account_sessions")
    op.execute("ALTER INDEX ix_official_sessions_user_id RENAME TO ix_account_sessions_user_id")
    op.execute(
        "ALTER TABLE account_sessions ADD COLUMN client VARCHAR(16) NOT NULL DEFAULT 'WEB' "
        "CHECK (client IN ('WEB', 'MOBILE'))"
    )

    op.execute(
        f"""
        CREATE TABLE road_evidence (
            id UUID PRIMARY KEY,
            stretch_id VARCHAR(128) NOT NULL,
            kind VARCHAR(32) NOT NULL CHECK (kind IN ({KINDS})),
            trust VARCHAR(16) NOT NULL CHECK (trust IN ({TRUST})),
            condition VARCHAR(16) NOT NULL CHECK (condition IN ({CONDITIONS})),
            confidence DOUBLE PRECISION CHECK (confidence IS NULL OR confidence BETWEEN 0 AND 1),
            source_key VARCHAR(160) NOT NULL,
            observed_at TIMESTAMP WITH TIME ZONE NOT NULL,
            valid_until TIMESTAMP WITH TIME ZONE,
            created_by UUID REFERENCES users(id),
            detail JSONB NOT NULL DEFAULT '{{}}'::jsonb,
            created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
            -- Only an official login can create official evidence, and only
            -- officials can close a road outright.
            CONSTRAINT ck_road_evidence_official
                CHECK ((kind = 'OFFICIAL_CLOSURE') = (trust = 'OFFICIAL')),
            CONSTRAINT ck_road_evidence_photo_is_model
                CHECK ((kind = 'PHOTO_MODEL') = (trust = 'MODEL')),
            CONSTRAINT ck_road_evidence_official_has_user
                CHECK (trust <> 'OFFICIAL' OR created_by IS NOT NULL)
        )
        """
    )
    op.execute("CREATE INDEX ix_road_evidence_stretch ON road_evidence (stretch_id, observed_at)")
    op.execute(
        f"""
        CREATE TABLE road_assessments (
            id BIGSERIAL PRIMARY KEY,
            stretch_id VARCHAR(128) NOT NULL,
            status VARCHAR(16) NOT NULL CHECK (status IN ({STATUSES})),
            confidence DOUBLE PRECISION NOT NULL CHECK (confidence BETWEEN 0 AND 1),
            reasons JSONB NOT NULL,
            evidence_ids JSONB NOT NULL,
            assessed_at TIMESTAMP WITH TIME ZONE NOT NULL
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_road_assessments_stretch_time "
        "ON road_assessments (stretch_id, assessed_at)"
    )
    op.execute(
        """
        CREATE TABLE road_stretch_risk (
            road_stretch_id VARCHAR(128) PRIMARY KEY,
            risk DOUBLE PRECISION NOT NULL CHECK (risk BETWEEN 0 AND 1),
            confidence DOUBLE PRECISION NOT NULL CHECK (confidence BETWEEN 0 AND 1),
            assessed TIMESTAMP WITH TIME ZONE NOT NULL,
            source VARCHAR(255),
            loaded_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now()
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE road_stretch_risk")
    op.execute("DROP TABLE road_assessments")
    op.execute("DROP TABLE road_evidence")
    op.execute("ALTER TABLE account_sessions DROP COLUMN client")
    op.execute("ALTER INDEX ix_account_sessions_user_id RENAME TO ix_official_sessions_user_id")
    op.execute("ALTER TABLE account_sessions RENAME TO official_sessions")
    op.execute(
        "ALTER TABLE account_credentials RENAME CONSTRAINT "
        "ck_account_credentials_username TO ck_official_credentials_username"
    )
    op.execute("ALTER TABLE account_credentials RENAME TO official_credentials")
