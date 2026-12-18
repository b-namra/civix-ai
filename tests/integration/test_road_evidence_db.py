"""Road evidence stored in PostgreSQL: evidence rows, verdicts with reasons,
the risk table, and the database refusing an anonymous official row."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.domain.enums import RoadCondition
from app.evidence.risk_table import DatabaseRiskTable, StretchRisk, replace_table
from app.evidence.service import DatabaseEvidenceRepository, RoadEvidenceService
from app.evidence.trust import RoadStatus
from tests.conftest import _require_db_url

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(60)]

PREFIX = f"test-{uuid.uuid4().hex[:8]}-"


@pytest_asyncio.fixture
async def factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Sessions inside one transaction that is rolled back afterwards."""
    engine = create_async_engine(_require_db_url(), poolclass=NullPool)
    connection = await engine.connect()
    outer = await connection.begin()
    try:
        yield async_sessionmaker(
            bind=connection,
            expire_on_commit=False,
            autoflush=False,
            join_transaction_mode="create_savepoint",
        )
    finally:
        await outer.rollback()
        await connection.close()
        await engine.dispose()


async def test_reports_and_verdicts_are_stored_with_reasons(factory) -> None:  # type: ignore[no-untyped-def]
    service = RoadEvidenceService(DatabaseEvidenceRepository(factory), cache_seconds=0)
    road = f"{PREFIX}road"
    now = datetime.now(tz=UTC)
    item, verdict = await service.submit_report(
        principal=None, stretch_id=road, condition=RoadCondition.IMPASSABLE, now=now
    )
    assert verdict.status is RoadStatus.CAUTION
    stored = await DatabaseEvidenceRepository(factory).since(now - timedelta(minutes=1))
    assert [e.trust.value for e in stored if e.id == item.id] == ["ANONYMOUS"]
    history = await service.history(road)
    assert history[0]["status"] == "CAUTION"
    assert {r["code"] for r in history[0]["reasons"]} >= {"TROUBLE_REPORTED", "MAP_ONLY"}
    verdicts = await service.current(now + timedelta(seconds=1), force=True)
    assert verdicts[road].status is RoadStatus.CAUTION
    # A second read with nothing new stores nothing new.
    assert len(await service.history(road)) == 1


async def test_the_database_refuses_anonymous_official_evidence(factory) -> None:  # type: ignore[no-untyped-def]
    now = datetime.now(tz=UTC)
    bad = [
        ("OFFICIAL_CLOSURE", "ANONYMOUS"),  # an official closure must be official
        ("CITIZEN_REPORT", "OFFICIAL"),  # a report can't claim official trust
    ]
    for kind, trust in bad:
        async with factory() as db:
            with pytest.raises(IntegrityError):  # noqa: PT012
                await db.execute(
                    text(
                        "INSERT INTO road_evidence (id, stretch_id, kind, trust, condition, "
                        "source_key, observed_at, detail, created_at) VALUES "
                        "(:id, :sid, :kind, :trust, 'IMPASSABLE', 'anonymous', :now, '{}', :now)"
                    ),
                    {
                        "id": uuid.uuid4(),
                        "sid": f"{PREFIX}x",
                        "kind": kind,
                        "trust": trust,
                        "now": now,
                    },
                )
            await db.rollback()


async def test_the_risk_table_round_trips(factory) -> None:  # type: ignore[no-untyped-def]
    assessed = datetime(2026, 7, 14, 6, 0, tzinfo=UTC)
    rows = [StretchRisk(f"{PREFIX}a", 0.8, 0.7, assessed, "test")]
    async with factory() as db:
        assert await replace_table(db, rows) == 1
    loaded = await DatabaseRiskTable(factory).load()
    assert set(loaded) == {f"{PREFIX}a"}
    assert loaded[f"{PREFIX}a"].risk == 0.8 and loaded[f"{PREFIX}a"].assessed == assessed
