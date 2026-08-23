"""Phase 0A initial schema: observations, incidents, urban state and external provenance.

Revision ID: 0001_phase0a_initial
Revises:
Create Date: 2026-08-22

"""

from __future__ import annotations

from typing import Sequence, Union

import geoalchemy2
from alembic import op
from sqlalchemy import Column, Float, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncConnection

from app.domain.base import Base
from app.domain import models  # noqa: F401  (register tables on metadata)

revision: str = "0001_phase0a_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SRID = 4326
PHASE0A_TABLE_NAMES = [
    "observations",
    "incidents",
    "incident_events",
    "urban_states",
    "weather_snapshots",
    "hydrology_snapshots",
    "hazard_observations",
]


def _create_phase0a_tables(conn: Connection) -> None:
    """Create only this revision's tables, even as later models are added."""
    tables = [Base.metadata.tables[name] for name in PHASE0A_TABLE_NAMES]
    Base.metadata.create_all(conn, tables=tables)


def upgrade() -> None:
    # PostGIS is required for the Geometry columns used throughout the schema.
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")

    # Create every Phase 0A table and its indexes from the domain metadata.
    bind = op.get_bind()
    if isinstance(bind, AsyncConnection):
        import asyncio

        asyncio.run(bind.run_sync(_create_phase0a_tables))
    else:
        _create_phase0a_tables(bind)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS hazard_observations CASCADE")
    op.execute("DROP TABLE IF EXISTS hydrology_snapshots CASCADE")
    op.execute("DROP TABLE IF EXISTS weather_snapshots CASCADE")
    op.execute("DROP TABLE IF EXISTS urban_states CASCADE")
    op.execute("DROP TABLE IF EXISTS incident_events CASCADE")
    op.execute("DROP TABLE IF EXISTS incidents CASCADE")
    op.execute("DROP TABLE IF EXISTS observations CASCADE")
    op.execute("DROP EXTENSION IF EXISTS postgis")
