# ruff: noqa: F811  (the `world` fixture is imported from the road-update tests)
"""Road evidence against PostGIS: real logins, stored reasons, official closures, risk table."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.domain.enums import RoadCondition, UserRole
from app.roadevidence.models import RoadAssessmentRow, RoadEvidenceItem
from app.roadevidence.risk_table import SqlRiskSource, read_file, store_readings
from app.roadevidence.rules import Status
from app.roadevidence.store import RoadEvidenceBoard, SqlRepository
from tests.integration.test_road_updates_api import World, _closure, _main, world  # noqa: F401

pytestmark = pytest.mark.asyncio

_, AB, BC, CD = _main()
EVIDENCE = "/api/v1/routing/evidence"


def _sql_board(world: World) -> RoadEvidenceBoard:
    board = RoadEvidenceBoard(
        SqlRepository(world.factory),
        risk=SqlRiskSource(world.factory),
        officials=world.service.updates.effects,  # type: ignore[union-attr]
    )
    world.service.evidence_board = board
    return board


async def _verdict(world: World) -> dict:  # type: ignore[type-arg]
    response = await world.client.get(f"/api/v1/routing/stretches/{BC}/assessment?history=10")
    assert response.status_code == 200, response.text
    return response.json()


async def test_signed_in_citizens_count_and_anonymous_requests_do_not(world: World) -> None:
    _sql_board(world)
    body = {"road_segment_id": BC, "condition": "IMPASSABLE"}
    anonymous = await world.client.post(EVIDENCE, json=body)
    assert anonymous.status_code == 201
    assert anonymous.json()["provenance"]["counted"] is False

    first = await world.token(UserRole.CITIZEN)
    second = await world.token(UserRole.CITIZEN)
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

    for _ in range(3):
        citizen = await world.token(UserRole.CITIZEN)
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
    board = _sql_board(world)
    path = tmp_path / "risk.csv"
    path.write_text(
        f"road_stretch_id,risk,confidence,assessed\n{BC},0.9,0.9,{datetime.now(UTC).isoformat()}\n",
        encoding="utf-8",
    )
    readings = read_file(path)
    async with world.factory() as db:
        assert await store_readings(db, readings, source="risk.csv") == 1
        assert await store_readings(db, readings, source="risk.csv") == 0  # no duplicates
    latest = await SqlRiskSource(world.factory).latest(BC)
    assert latest is not None and (latest.risk, latest.confidence) == (0.9, 0.9)
    assert (await SqlRiskSource(world.factory).latest(AB)) is None
    result = await board.assess(BC)
    assert (result.status, result.reasons[0].code) == (Status.CAUTION, "RISK_TABLE")
    assert (await board.assess(CD)).status is Status.UNKNOWN
