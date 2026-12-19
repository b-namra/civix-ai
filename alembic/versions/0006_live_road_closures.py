"""Official login and official road updates with a full, append-only history.

Revision ID: 0006_live_road_closures
Revises: 0005_kathmandu_road_network
Create Date: 2026-12-17

* ``official_credentials``: a scrypt password hash for a municipal user. There
  is no sign-up endpoint; rows are created by an administrator script.
* ``official_sessions``: only the SHA-256 of each session token is stored, so a
  leaked database can't be used to sign in.
* ``road_updates``: closures, vehicle restrictions, one-way changes and
  slowdowns. Rows are never deleted (a trigger refuses DELETE); ending an
  update early sets ``ended_at``.
* ``road_update_events``: every create, edit, early end and extension, with
  before/after snapshots. Rows can't be changed or deleted.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0006_live_road_closures"
down_revision: str | None = "0005_kathmandu_road_network"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

KINDS = "'CLOSED', 'VEHICLE_RESTRICTION', 'ONE_WAY', 'SLOW'"
CAUSES = (
    "'CONSTRUCTION', 'WATERLOGGING', 'FLOOD', 'FALLEN_TREE', 'ACCIDENT', "
    "'LANDSLIDE', 'EVENT', 'OTHER'"
)
ACTIONS = "'CREATED', 'EDITED', 'ENDED_EARLY', 'EXTENDED'"


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE official_credentials (
            user_id UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            username VARCHAR(64) NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            failed_attempts INTEGER NOT NULL DEFAULT 0,
            locked_until TIMESTAMP WITH TIME ZONE,
            password_changed_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
            CONSTRAINT ck_official_credentials_username CHECK (username = lower(username))
        )
        """
    )
    op.execute(
        """
        CREATE TABLE official_sessions (
            id UUID PRIMARY KEY,
            token_hash CHAR(64) NOT NULL UNIQUE,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
            expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
            revoked_at TIMESTAMP WITH TIME ZONE
        )
        """
    )
    op.execute("CREATE INDEX ix_official_sessions_user_id ON official_sessions (user_id)")
    op.execute(
        f"""
        CREATE TABLE road_updates (
            id UUID PRIMARY KEY,
            municipality_id UUID NOT NULL REFERENCES municipalities(id),
            kind VARCHAR(32) NOT NULL CHECK (kind IN ({KINDS})),
            cause VARCHAR(32) NOT NULL CHECK (cause IN ({CAUSES})),
            segments JSONB NOT NULL,
            allowed_vehicles JSONB NOT NULL DEFAULT '[]'::jsonb,
            slowdown_factor DOUBLE PRECISION,
            starts_at TIMESTAMP WITH TIME ZONE NOT NULL,
            expected_end_at TIMESTAMP WITH TIME ZONE,
            ended_at TIMESTAMP WITH TIME ZONE,
            note TEXT,
            road_names JSONB NOT NULL DEFAULT '[]'::jsonb,
            geometry JSONB NOT NULL,
            import_version VARCHAR(128),
            created_by UUID NOT NULL REFERENCES users(id),
            updated_by UUID NOT NULL REFERENCES users(id),
            created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
            version INTEGER NOT NULL DEFAULT 1,
            CONSTRAINT ck_road_updates_window
                CHECK (expected_end_at IS NULL OR expected_end_at > starts_at),
            CONSTRAINT ck_road_updates_slowdown
                CHECK (slowdown_factor IS NULL OR slowdown_factor >= 1)
        )
        """
    )
    op.execute("CREATE INDEX ix_road_updates_municipality ON road_updates (municipality_id)")
    op.execute("CREATE INDEX ix_road_updates_window ON road_updates (starts_at, expected_end_at)")
    op.execute(
        f"""
        CREATE TABLE road_update_events (
            id BIGSERIAL PRIMARY KEY,
            road_update_id UUID NOT NULL REFERENCES road_updates(id),
            action VARCHAR(16) NOT NULL CHECK (action IN ({ACTIONS})),
            actor_id UUID NOT NULL REFERENCES users(id),
            at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
            before JSONB,
            after JSONB NOT NULL,
            reason TEXT
        )
        """
    )
    op.execute("CREATE INDEX ix_road_update_events_update ON road_update_events (road_update_id)")
    op.execute(
        """
        CREATE FUNCTION civix_refuse_change() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION '% on % is not allowed: road updates keep a full history',
                TG_OP, TG_TABLE_NAME;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        "CREATE TRIGGER road_updates_no_delete BEFORE DELETE ON road_updates "
        "FOR EACH ROW EXECUTE FUNCTION civix_refuse_change()"
    )
    op.execute(
        "CREATE TRIGGER road_update_events_append_only BEFORE UPDATE OR DELETE "
        "ON road_update_events FOR EACH ROW EXECUTE FUNCTION civix_refuse_change()"
    )


def downgrade() -> None:
    op.execute("DROP TABLE road_update_events")
    op.execute("DROP TRIGGER road_updates_no_delete ON road_updates")
    op.execute("DROP TABLE road_updates")
    op.execute("DROP FUNCTION civix_refuse_change()")
    op.execute("DROP TABLE official_sessions")
    op.execute("DROP TABLE official_credentials")
