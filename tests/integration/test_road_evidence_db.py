# ruff: noqa: F811  (the `world` fixture is imported from the road-update tests)
"""Road evidence against PostGIS: real logins, stored reasons, official closures, risk table."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.domain.enums import RoadCondition, UserRole
from app.infrastructure.config import settings
from app.roadevidence.models import RoadAssessmentRow, RoadEvidenceItem
from app.roadevidence.rain import RainLedger
from app.roadevidence.risk_table import SqlRiskSource, read_file, store_readings
from app.roadevidence.rules import DEFAULT_PARAMS, Params, Status
from app.roadevidence.store import RoadEvidenceBoard, SqlRepository
from tests.integration.test_road_updates_api import World, _closure, _main, world  # noqa: F401

pytestmark = pytest.mark.asyncio

_, AB, BC, CD = _main()
EVIDENCE = "/api/v1/routing/evidence"


@pytest.fixture(autouse=True)
def _one_trusted_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "trusted_proxy_hops", 1)


def _from(address: str, headers: dict[str, str] | None = None) -> dict[str, str]:
    return {**(headers or {}), "X-Forwarded-For": address}


def _sql_board(
    world: World, params: Params = DEFAULT_PARAMS, rain: RainLedger | None = None
) -> RoadEvidenceBoard:
    board = RoadEvidenceBoard(
        SqlRepository(world.factory),
        risk=SqlRiskSource(world.factory),
        rain=rain,
        officials=world.service.updates.effects,  # type: ignore[union-attr]
        params=params,
    )
    world.service.evidence_board = board
    return board


async def _verdict(world: World) -> dict:  # type: ignore[type-arg]
    response = await world.client.get(f"/api/v1/routing/stretches/{BC}/assessment?history=10")
    assert response.status_code == 200, response.text
    return response.json()


async def test_signed_in_citizens_count_and_anonymous_requests_do_not(world: World) -> None:
    # The test accounts are minutes old; this test is about signing in, not account age.
    _sql_board(world, Params(new_account_age=timedelta(0)))
    body = {"road_segment_id": BC, "condition": "IMPASSABLE"}
    anonymous = await world.client.post(EVIDENCE, json=body, headers=_from("203.0.113.1"))
    assert anonymous.status_code == 201
    assert anonymous.json()["provenance"]["counted"] is False

    first = _from("198.51.100.1", await world.token(UserRole.CITIZEN))
    second = _from("198.51.100.2", await world.token(UserRole.CITIZEN))
    for headers in (first, first, first):
        assert (await world.client.post(EVIDENCE, json=body, headers=headers)).status_code == 201
    assert (await _verdict(world))["status"] == "CAUTION"  # three reports, one person
    assert (await world.client.post(EVIDENCE, json=body, headers=second)).status_code == 201
    verdict = await _verdict(world)
    assert verdict["status"] == "LIKELY_BLOCKED"

    async with world.factory() as db:
        items = (await db.execute(select(RoadEvidenceItem))).scalars().all()
        assert sorted(i.reporter_user_id is None for i in items) == [False] * 4 + [True]
        stored = (
            (await db.execute(select(RoadAssessmentRow).order_by(RoadAssessmentRow.computed_at)))
            .scalars()
            .all()
        )
    assert stored[-1].status == "LIKELY_BLOCKED"
    assert {r["code"] for r in stored[-1].reasons} >= {"CITIZEN_BLOCKED", "INDEPENDENT_CITIZENS"}
    assert [row.status for row in stored][:2] == ["UNKNOWN", "CAUTION"]


async def test_an_official_closure_wins_over_citizens_through_the_real_api(world: World) -> None:
    board = _sql_board(world)
    official = await world.token(UserRole.MUNICIPAL_OPERATOR)
    created = await world.client.post(
        "/api/v1/official/road-updates", json=_closure(BC), headers=official
    )
    assert created.status_code == 201, created.text

    for n in range(3):
        citizen = _from(f"198.51.100.{n + 10}", await world.token(UserRole.CITIZEN))
        reported = await world.client.post(
            EVIDENCE, json={"road_segment_id": BC, "condition": "PASSABLE"}, headers=citizen
        )
        assert reported.status_code == 201
    verdict = await _verdict(world)
    assert (verdict["status"], verdict["confidence"]) == ("CLOSED", 1.0)
    assert verdict["reasons"][0]["code"] == "OFFICIAL_CLOSURE"
    assert verdict["reasons"][0]["ref"] == created.json()["id"]
    await board.refresh()
    assert not board.effects()  # the official effect is the only one routing needs


async def test_stored_evidence_and_assessments_cannot_be_rewritten(world: World) -> None:
    board = _sql_board(world)
    await board.submit_citizen(BC, RoadCondition.IMPASSABLE, reporter=None)
    for statement in (
        "UPDATE road_evidence_items SET condition = 'PASSABLE'",
        "DELETE FROM road_evidence_items",
        "UPDATE road_assessments SET status = 'OPEN'",
        "DELETE FROM road_assessments",
    ):
        async with world.factory() as db:
            with pytest.raises(DBAPIError, match="append-only"):
                await db.execute(text(statement))


async def test_the_risk_table_loads_from_a_file_into_the_table(
    world: World, tmp_path: Path
) -> None:
    rain = RainLedger()
    board = _sql_board(world, rain=rain)
    now = datetime.now(UTC)
    path = tmp_path / "risk.csv"
    path.write_text(
        "road_stretch_id,risk,confidence,assessed,assessed_at\n"
        f"{BC},0.95,0.9,true,{now.isoformat()}\n{CD},0.9,0.9,false,{now.isoformat()}\n",
        encoding="utf-8",
    )
    readings = read_file(path)
    async with world.factory() as db:
        assert await store_readings(db, readings, source="risk.csv") == 2
        assert await store_readings(db, readings, source="risk.csv") == 0  # no duplicates
    latest = await SqlRiskSource(world.factory).latest(BC)
    assert latest is not None and (latest.risk, latest.confidence, latest.assessed) == (
        0.95,
        0.9,
        True,
    )
    assert (await SqlRiskSource(world.factory).latest(AB)) is None
    unassessed = await SqlRiskSource(world.factory).latest(CD)
    assert unassessed is not None and unassessed.assessed is False
    # Dry: the risk table has no effect.
    assert (await board.assess(BC)).reasons[0].code == "RISK_NO_RAIN"
    for stretch in (BC, CD):
        rain.set_rate(stretch, now - timedelta(hours=3), 15.0)  # 45 mm in 3 h
    result = await board.assess(BC)
    assert (result.status, result.reasons[0].code) == (Status.CAUTION, "RISK_TABLE")
    assert (await board.assess(CD)).reasons[0].code == "RISK_NOT_ASSESSED"


async def test_five_fresh_accounts_on_one_address_through_the_real_api(world: World) -> None:
    board = _sql_board(world)
    body = {"road_segment_id": BC, "condition": "IMPASSABLE"}
    for _ in range(5):
        headers = _from("203.0.113.77", await world.token(UserRole.CITIZEN))
        headers["X-Device-Id"] = "same-phone"
        assert (await world.client.post(EVIDENCE, json=body, headers=headers)).status_code == 201
    verdict = await _verdict(world)
    codes = [r["code"] for r in verdict["reasons"]]
    assert verdict["status"] not in {"CAUTION", "LIKELY_BLOCKED"}
    assert {"SAME_SOURCE_IGNORED", "NEW_ACCOUNTS_DISCOUNTED"} <= set(codes)
    await board.refresh()
    assert board.effects() == []
    async with world.factory() as db:
        items = (await db.execute(select(RoadEvidenceItem))).scalars().all()
    assert len(items) == 5 and len({i.reporter_user_id for i in items}) == 5
    assert len({i.source_hash for i in items}) == 1 and len({i.device_hash for i in items}) == 1
    assert all(i.reporter_since is not None for i in items)
    # Only keyed hashes are stored, never the address or the device id.
    assert all("203.0.113.77" not in str(vars(i)) for i in items)
    assert all("same-phone" not in str(vars(i)) for i in items)
