"""Place search: named places and roads from the OpenStreetMap extract.

Revision ID: 0007_place_search
Revises: 0006_live_road_closures
Create Date: 2026-12-18

* ``places``: one row per named place, junction, facility, landmark or road
  group, written by ``scripts/import_places.py`` from the same OSM file as the
  road network. ``search_text`` holds every name (English, Nepali, other
  names) in lower case for trigram search.
* ``pg_trgm`` gives typo-tolerant matching; it ships with PostgreSQL and is a
  trusted extension, so the app user can enable it.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0007_place_search"
down_revision: str | None = "0006_live_road_closures"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.execute(
        """
        CREATE TABLE places (
            id varchar(64) PRIMARY KEY,
            name text NOT NULL,
            name_en text,
            name_ne text,
            kind varchar(32) NOT NULL,
            label varchar(64) NOT NULL,
            importance smallint NOT NULL DEFAULT 0,
            search_text text NOT NULL,
            geom geometry(Point, 4326) NOT NULL,
            osm_ref varchar(32) NOT NULL,
            import_version varchar(128),
            osm_base timestamptz,
            imported_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX ix_places_search_trgm ON places USING gin (search_text gin_trgm_ops)")
    op.execute("CREATE INDEX ix_places_geom ON places USING gist (geom)")
    op.execute("CREATE INDEX ix_places_kind ON places (kind)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS places")
