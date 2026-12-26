"""The demo seed writes only labelled rows, refreshes them on a rerun, and removes them."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app import demo_data
from app.domain.core_models import IncidentObservation
from app.domain.models import Incident, Observation

pytestmark = pytest.mark.asyncio


async def test_seed_refresh_and_remove(db_engine: Any) -> None:
    ids = [item.id for item in demo_data.incidents()]
    async with db_engine.connect() as connection:
        outer = await connection.begin()
        factory = async_sessionmaker(
            bind=connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
        )
        try:
            now = datetime.now(UTC)
            async with factory() as db:
                assert await demo_data.seed_incidents(db, now) == (len(ids), 0)
            async with factory() as db:
                rows = (await db.execute(select(Incident).where(Incident.id.in_(ids)))).scalars()
                rows = list(rows)
                assert len(rows) == len(ids)
                assert all(r.subtype.startswith(demo_data.DEMO_LABEL) for r in rows)
                assert all(r.severity_score is not None for r in rows)
                observations = (
                    await db.execute(select(Observation).where(Observation.incident_id.in_(ids)))
                ).scalars()
                assert all(o.raw_payload == {"demo": True, "synthetic": True} for o in observations)

            later = now + timedelta(days=3)
            async with factory() as db:
                assert await demo_data.seed_incidents(db, later) == (0, len(ids))
                newest = await db.scalar(
                    select(func.max(Incident.last_seen_at)).where(Incident.id.in_(ids))
                )
                assert newest > now + timedelta(days=2)  # times moved back to recent

            async with factory() as db:
                counts, roads = await demo_data.remove(db)
            assert counts["incidents"] == len(ids) and roads == []
            async with factory() as db:
                left = await db.scalar(
                    select(func.count()).select_from(Incident).where(Incident.id.in_(ids))
                )
                links = await db.scalar(
                    select(func.count())
                    .select_from(IncidentObservation)
                    .where(IncidentObservation.incident_id.in_(ids))
                )
                assert (left, links) == (0, 0)
        finally:
            await outer.rollback()
