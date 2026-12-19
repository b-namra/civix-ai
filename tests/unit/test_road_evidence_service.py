"""The road evidence service: from reports to routing, with the earlier anonymous-closure case."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.main import app
from app.domain.enums import RoadCondition, RoadUpdateDirection, UserRole
from app.infrastructure.config import settings
from app.roadevidence.rules import Status
from app.roadevidence.store import InMemoryRepository, RoadEvidenceBoard
from app.routing.conditions import ALL_VEHICLES, ConditionSource, StretchEffect
from app.routing.osm_network import stretch_id
from app.security.auth import optional_principal
from app.security.rbac import Principal
from tests.unit.test_road_network import MAIN_NODES, MAIN_WAYS
from tests.unit.test_routing_api import TRIP, _live_service, _stretches

MIDDLE = stretch_id([2, 3])
URL = "/api/v1/routing/evidence"


@pytest.fixture(autouse=True)
def _no_overrides(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    # One trusted proxy, so each test can say which address a report came from.
    monkeypatch.setattr(settings, "trusted_proxy_hops", 1)
    yield
    app.dependency_overrides.clear()


#: An account old enough to count fully.
SETTLED = datetime(2025, 1, 1, tzinfo=UTC)


def _sign_in(user: uuid.UUID | None, since: datetime | None = SETTLED) -> None:
    if user is None:
        app.dependency_overrides.pop(optional_principal, None)
    else:
        principal = Principal(
            user_id=user, role=UserRole.CITIZEN, municipality_id=None, account_created_at=since
        )
        app.dependency_overrides[optional_principal] = lambda: principal


def _address(user: uuid.UUID | None) -> str:
    """A different network address per person, unless a test says otherwise."""
    return "203.0.113.9" if user is None else f"198.51.100.{user.int % 250 + 1}"


async def _report(
    client: AsyncClient,
    user: uuid.UUID | None,
    condition: str = "IMPASSABLE",
    *,
    address: str | None = None,
    device: str | None = None,
    since: datetime | None = SETTLED,
    expect: int = 201,
) -> dict:  # type: ignore[type-arg]
    _sign_in(user, since)
    headers = {"X-Forwarded-For": address or _address(user)}
    if device:
        headers["X-Device-Id"] = device
    response = await client.post(
        URL, json={"road_segment_id": MIDDLE, "condition": condition}, headers=headers
    )
    assert response.status_code == expect, response.text
    return response.json()  # type: ignore[no-any-return]


async def _verdict(client: AsyncClient) -> dict:  # type: ignore[type-arg]
    response = await client.get(f"/api/v1/routing/stretches/{MIDDLE}/assessment?history=5")
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.asyncio
async def test_anonymous_reports_never_close_a_road_however_many(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _live_service(monkeypatch, MAIN_NODES, MAIN_WAYS)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        before = (await client.post("/api/v1/routes/plan", json=TRIP)).json()
        assert MIDDLE in _stretches(before)
        for _ in range(30):
            await _report(client, None)
        # A forged claim to be an official is refused outright, as before.
        forged = await client.post(
            URL,
            json={
                "road_segment_id": MIDDLE,
                "condition": "IMPASSABLE",
                "source_type": "MUNICIPALITY_REPORT",
            },
        )
        assert forged.status_code == 422
        after = (await client.post("/api/v1/routes/plan", json=TRIP)).json()
        assert MIDDLE in _stretches(after)
        verdict = await _verdict(client)
    assert verdict["status"] == "UNKNOWN"
    assert verdict["reasons"][0]["code"] == "ANONYMOUS_IGNORED"
    assert service.evidence_board.effects() == []
    # They are kept for the record, and the record says they were not counted.
    repo = service.evidence_board.repository
    assert isinstance(repo, InMemoryRepository) and len(repo.items) == 30
    assert all(item.reporter is None for item in repo.items)


@pytest.mark.asyncio
async def test_several_independent_citizens_close_a_road_one_does_not(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _live_service(monkeypatch, MAIN_NODES, MAIN_WAYS)
    alice, bob = uuid.uuid4(), uuid.uuid4()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for _ in range(5):  # the same citizen again and again is still one voice
            await _report(client, alice)
        assert (await _verdict(client))["status"] == "CAUTION"
        assert not any(e.blocked for e in service.evidence_board.effects())

        await _report(client, bob)
        verdict = await _verdict(client)
        assert verdict["status"] == "LIKELY_BLOCKED"
        assert "INDEPENDENT_CITIZENS" in {r["code"] for r in verdict["reasons"]}
        await service.evidence_board.refresh()
        plan = (await client.post("/api/v1/routes/plan", json=TRIP)).json()
    # The road is much slower now, so the route goes around it, but it is not closed.
    assert MIDDLE not in _stretches(plan)
    [effect] = service.evidence_board.effects()
    assert effect.source is ConditionSource.CITIZEN_REPORT
    assert not effect.blocked and effect.time_factor == 4.0
    # The reasons are stored, so the decision can be explained later.
    stored = await service.evidence_board.history(MIDDLE, 10)
    assert stored[0].status is Status.LIKELY_BLOCKED
    assert {r.code for r in stored[0].reasons} >= {"CITIZEN_BLOCKED", "INDEPENDENT_CITIZENS"}


@pytest.mark.asyncio
async def test_a_photo_result_alone_never_closes_a_road() -> None:
    board = RoadEvidenceBoard()
    for _ in range(20):
        await board.submit_photo_result(MIDDLE, RoadCondition.IMPASSABLE, 1.0)
    await board.refresh()
    result = await board.assess(MIDDLE)
    assert result.status is Status.CAUTION
    assert not any(e.blocked for e in board.effects())


@pytest.mark.asyncio
async def test_an_official_closure_beats_any_number_of_citizens() -> None:
    now = datetime.now(UTC)
    closure = StretchEffect(
        stretch_id=MIDDLE,
        direction=RoadUpdateDirection.BOTH,
        starts_at=now - timedelta(hours=1),
        ends_at=now + timedelta(hours=1),
        blocked=ALL_VEHICLES,
        source=ConditionSource.OFFICIAL,
        update_id="official-1",
    )
    board = RoadEvidenceBoard(officials=lambda: [closure])
    for _ in range(10):
        await board.submit_citizen(MIDDLE, RoadCondition.PASSABLE, reporter=str(uuid.uuid4()))
    result = await board.assess(MIDDLE)
    assert (result.status, result.confidence) == (Status.CLOSED, 1.0)
    assert result.reasons[0].ref == "official-1"
    await board.refresh()
    assert board.effects() == []  # the official effect already covers it; nothing is added


@pytest.mark.asyncio
async def test_evidence_decays_with_age() -> None:
    clock = [datetime.now(UTC)]
    board = RoadEvidenceBoard(clock=lambda: clock[0])
    for _ in range(2):
        await board.submit_citizen(MIDDLE, RoadCondition.IMPASSABLE, reporter=str(uuid.uuid4()))
    assert (await board.assess(MIDDLE)).status is Status.LIKELY_BLOCKED
    clock[0] += timedelta(hours=4)
    assert (await board.assess(MIDDLE)).status is not Status.LIKELY_BLOCKED
    clock[0] += timedelta(hours=3)
    assert (await board.assess(MIDDLE)).status is Status.UNKNOWN
    await board.refresh()
    assert board.effects() == []
    # Every change of mind is on the record.
    statuses = [a.status for a in await board.history(MIDDLE, 10)]
    assert statuses[0] is Status.UNKNOWN and Status.LIKELY_BLOCKED in statuses
