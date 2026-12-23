"""Citizen account: notification settings, saved places, and erasing a reporter.

Revision ID: 0016_citizen_account
Revises: 0015_garbage_category
Create Date: 2026-12-23

* ``user_preferences``: one row per user (language, push, which alerts, quiet hours).
* ``saved_places``: a user's named places (home, work, ...).
* ``road_evidence_items`` stays append-only, but erasing a user may now blank every
  field that could point back to them (reporter, account age, network and device
  hashes, note, media reference) in one update, and nothing else.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0016_citizen_account"
down_revision: str | None = "0015_garbage_category"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_PERSONAL = "'reporter_user_id', 'reporter_since', 'source_hash', 'device_hash', 'notes', 'media_reference'"


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE user_preferences (
            user_id UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            language VARCHAR(2) NOT NULL DEFAULT 'en' CHECK (language IN ('en', 'ne')),
            push_enabled BOOLEAN NOT NULL DEFAULT true,
            road_reports BOOLEAN NOT NULL DEFAULT true,
            official BOOLEAN NOT NULL DEFAULT true,
            rain BOOLEAN NOT NULL DEFAULT true,
            report_updates BOOLEAN NOT NULL DEFAULT true,
            quiet_start TIME,
            quiet_end TIME,
            quiet_allows_official BOOLEAN NOT NULL DEFAULT true,
            timezone VARCHAR(64) NOT NULL DEFAULT 'Asia/Kathmandu',
            updated_at TIMESTAMPTZ NOT NULL,
            CHECK ((quiet_start IS NULL) = (quiet_end IS NULL))
        )
        """
    )
    op.execute(
        """
        CREATE TABLE saved_places (
            id UUID PRIMARY KEY,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            name VARCHAR(80) NOT NULL,
            kind VARCHAR(8) NOT NULL DEFAULT 'OTHER' CHECK (kind IN ('HOME', 'WORK', 'OTHER')),
            latitude DOUBLE PRECISION NOT NULL CHECK (latitude BETWEEN -90 AND 90),
            longitude DOUBLE PRECISION NOT NULL CHECK (longitude BETWEEN -180 AND 180),
            address VARCHAR(255),
            created_at TIMESTAMPTZ NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL
        )
        """
    )
    op.execute("CREATE INDEX ix_saved_places_user_id ON saved_places (user_id)")
    op.execute(
        f"""
        CREATE OR REPLACE FUNCTION road_evidence_items_guard() RETURNS trigger AS $$
        BEGIN
            -- Append-only, except that erasing a user may blank what points back to them.
            IF TG_OP = 'UPDATE'
               AND NEW.reporter_user_id IS NULL AND NEW.reporter_since IS NULL
               AND NEW.source_hash IS NULL AND NEW.device_hash IS NULL
               AND NEW.notes IS NULL AND NEW.media_reference IS NULL
               AND (to_jsonb(NEW) - ARRAY[{_PERSONAL}]) = (to_jsonb(OLD) - ARRAY[{_PERSONAL}]) THEN
                RETURN NEW;
            END IF;
            RAISE EXCEPTION 'road_evidence_items rows are append-only';
        END;
        $$ LANGUAGE plpgsql
        """
    )


def downgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION road_evidence_items_guard() RETURNS trigger AS $$
        BEGIN
            IF TG_OP = 'UPDATE' AND NEW.reporter_user_id IS NULL
               AND (to_jsonb(NEW) - 'reporter_user_id') = (to_jsonb(OLD) - 'reporter_user_id') THEN
                RETURN NEW;
            END IF;
            RAISE EXCEPTION 'road_evidence_items rows are append-only';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute("DROP TABLE IF EXISTS saved_places")
    op.execute("DROP TABLE IF EXISTS user_preferences")
