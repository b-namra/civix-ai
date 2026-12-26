"""Abuse hardening: reported verdicts only slow roads, Sybil reports count once, rate limits.

* Citizens' "likely blocked" adds a capped time penalty and never removes a stretch
  from the routing graph. Only an official closure removes one.
* Five fresh accounts behind one address and one device are one weak voice.
* Reports are limited per account and per address.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.main import app
from app.domain.enums import RoadCondition, RoadUpdateDirection, UserRole, Vehicle
from app.infrastructure.config import settings
from app.roadevidence.reporting import (
    MemoryRateLimiter,
    RateLimiterUnavailable,
    RedisRateLimiter,
    get_report_limiter,
    keyed_hash,
)
from app.roadevidence.rules import Params, Report, Source, Status, assess
from app.roadevidence.store import RoadEvidenceBoard, effect_for
from app.routing.conditions import ALL_VEHICLES, ConditionSource, RoadConditions, StretchEffect
from app.routing.osm_network import stretch_id
from app.security.auth import optional_principal
from app.security.rbac import Principal
from tests.unit.test_road_network import MAIN_NODES, MAIN_WAYS
from tests.unit.test_routing_api import TRIP, _live_service, _stretches

MIDDLE = stretch_id([2, 3])
URL = "/api/v1/routing/evidence"
NOW = datetime(2026, 7, 10, 6, 0, tzinfo=UTC)
SETTLED = datetime(2025, 1, 1, tzinfo=UTC)
#: Main Road only: it is one stretch, A-D, and the one way from A to D.
ONLY_MAIN = [MAIN_WAYS[0]]
WHOLE = stretch_id([1, 2, 3, 4])


@pytest.fixture(autouse=True)
def _setup(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(settings, "trusted_proxy_hops", 1)
    yield
    app.dependency_overrides.clear()


def _as(user: uuid.UUID | None, since: datetime | None) -> None:
    if user is None:
        app.dependency_overrides.pop(optional_principal, None)
        return
    principal = Principal(
        user_id=user, role=UserRole.CITIZEN, municipality_id=None, account_created_at=since
    )
    app.dependency_overrides[optional_principal] = lambda: principal


async def _post(
    client: AsyncClient,
    user: uuid.UUID | None,
    *,
    address: str,
    device: str | None = None,
    since: datetime | None = SETTLED,
    stretch: str = MIDDLE,
) -> int:
    _as(user, since)
    headers = {"X-Forwarded-For": address}
    if device:
        headers["X-Device-Id"] = device
    response = await client.post(
        URL, json={"road_segment_id": stretch, "condition": "IMPASSABLE"}, headers=headers
    )
    return response.status_code


async def _verdict(client: AsyncClient, stretch: str = MIDDLE) -> dict:  # type: ignore[type-arg]
    response = await client.get(f"/api/v1/routing/stretches/{stretch}/assessment")
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


# --------------------------------------------------------------------- 1a: no removal


@pytest.mark.asyncio
async def test_likely_blocked_only_slows_a_road_and_never_removes_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two independent citizens make the road LIKELY_BLOCKED. On a map where it is the
    only way from A to D, the route still goes through it, just slower. An official
    closure is the only thing that takes it out of the graph."""
    service = _live_service(monkeypatch, MAIN_NODES, ONLY_MAIN)
    async with _client() as client:
        before = (await client.post("/api/v1/routes/plan", json=TRIP)).json()
        for n in range(2):
            address = f"198.51.100.{n + 1}"
            assert await _post(client, uuid.uuid4(), address=address, stretch=WHOLE) == 201
        assert (await _verdict(client, WHOLE))["status"] == "LIKELY_BLOCKED"
        await service.evidence_board.refresh()
        after = await client.post("/api/v1/routes/plan", json=TRIP)
    assert after.status_code == 200, after.text
    assert WHOLE in _stretches(after.json())
    assert after.json()["duration_seconds"] > before["duration_seconds"]

    [effect] = service.evidence_board.effects()
    assert effect.blocked == frozenset() and effect.source is ConditionSource.CITIZEN_REPORT
    conditions = await service.conditions()
    for vehicle in Vehicle:
        for forward in (True, False):
            state = conditions.condition_at(WHOLE, forward, datetime.now(UTC), vehicle)
            assert state.passable and 1.0 < state.time_factor <= 4.0

    # Only an official closure removes it.
    closure = StretchEffect(
        stretch_id=WHOLE,
        direction=RoadUpdateDirection.BOTH,
        starts_at=datetime.now(UTC) - timedelta(minutes=1),
        ends_at=None,
        blocked=ALL_VEHICLES,
        source=ConditionSource.OFFICIAL,
        update_id="official-1",
    )
    network = await service.network()
    closed = RoadConditions(network, [closure, effect])
    assert not closed.condition_at(WHOLE, True, datetime.now(UTC), Vehicle.CAR).passable


def test_the_time_penalty_is_capped_whatever_the_parameters_say() -> None:
    reports = [
        Report(f"r{n}", Source.CITIZEN, RoadCondition.IMPASSABLE, NOW, reporter=f"u{n}")
        for n in range(10)
    ]
    greedy = Params(likely_blocked_time_factor=50.0, max_reported_time_factor=4.0)
    result = assess(MIDDLE, NOW, reports=reports, params=greedy)
    assert result.status is Status.LIKELY_BLOCKED
    effect = effect_for(result, NOW, greedy)
    assert effect is not None and effect.blocked == frozenset() and effect.time_factor == 4.0
    caution = assess(MIDDLE, NOW, reports=reports[:1], params=greedy)
    slow = effect_for(caution, NOW, greedy)
    assert slow is not None and slow.time_factor == greedy.caution_time_factor


@pytest.mark.asyncio
async def test_no_reported_effect_ever_blocks_a_vehicle() -> None:
    """Whatever mix of citizens and photos arrives, the board's effects block nothing."""
    board = RoadEvidenceBoard(clock=lambda: NOW)
    for n in range(6):
        await board.submit_citizen(MIDDLE, RoadCondition.IMPASSABLE, reporter=f"u{n}")
        await board.submit_photo_result(MIDDLE, RoadCondition.IMPASSABLE, 1.0)
    await board.refresh()
    assert board.effects() and all(e.blocked == frozenset() for e in board.effects())


# --------------------------------------------------------------------- 1b: Sybil


@pytest.mark.asyncio
async def test_five_fresh_accounts_on_one_address_and_device_are_one_weak_voice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _live_service(monkeypatch, MAIN_NODES, MAIN_WAYS)
    fresh = datetime.now(UTC) - timedelta(hours=1)
    async with _client() as client:
        for _ in range(5):
            status = await _post(
                client, uuid.uuid4(), address="203.0.113.50", device="phone-1", since=fresh
            )
            assert status == 201
        verdict = await _verdict(client)
        await service.evidence_board.refresh()
        plan = (await client.post("/api/v1/routes/plan", json=TRIP)).json()
    codes = {r["code"] for r in verdict["reasons"]}
    assert verdict["status"] not in {"LIKELY_BLOCKED", "CAUTION"}
    assert {"SAME_SOURCE_IGNORED", "NEW_ACCOUNTS_DISCOUNTED"} <= codes
    assert [r["code"] for r in verdict["reasons"]].count("CITIZEN_BLOCKED") <= 1
    assert service.evidence_board.effects() == []
    assert MIDDLE in _stretches(plan)


def _sybil(
    n: int, *, address: str | None, device: str | None, age: timedelta, spread: bool = False
) -> list[Report]:
    return [
        Report(
            f"r{i}",
            Source.CITIZEN,
            RoadCondition.IMPASSABLE,
            NOW - timedelta(minutes=i),
            reporter=f"u{i}",
            source_key=None if address is None else (f"{address}{i}" if spread else address),
            device_key=None if device is None else (f"{device}{i}" if spread else device),
            account_age=age,
        )
        for i in range(n)
    ]


def test_sybil_rules_counted_one_per_address_and_new_accounts_weigh_little() -> None:
    young, old = timedelta(hours=2), timedelta(days=60)
    params = Params()
    same = assess(MIDDLE, NOW, reports=_sybil(5, address="ip", device="dev", age=young))
    assert same.status is Status.OPEN  # one discounted report: below the caution line
    assert (same.inputs["citizens_counted"], same.inputs["same_source_ignored"]) == (1, 4)
    assert same.inputs["new_accounts"] == 5

    # Old accounts from one address are still one voice: a caution, not a blockage.
    shared = assess(MIDDLE, NOW, reports=_sybil(5, address="ip", device=None, age=old))
    assert shared.status is Status.CAUTION and shared.inputs["citizens_counted"] == 1
    # The same device on different addresses is one voice too.
    device = assess(MIDDLE, NOW, reports=_sybil(5, address="ip", device="d", age=old, spread=False))
    assert device.inputs["citizens_counted"] == 1

    # Five fresh accounts on five addresses still cannot call a road blocked.
    spread_young = assess(
        MIDDLE, NOW, reports=_sybil(5, address="ip", device="d", age=young, spread=True)
    )
    assert spread_young.status is not Status.LIKELY_BLOCKED
    assert spread_young.inputs["citizens_counted"] == 5

    # Control: two settled accounts on different addresses and devices do.
    honest = assess(MIDDLE, NOW, reports=_sybil(2, address="ip", device="d", age=old, spread=True))
    assert honest.status is Status.LIKELY_BLOCKED

    # The window: the same address counts again once its earlier report is outside it.
    late = Params(source_window=timedelta(minutes=30), max_age=timedelta(hours=6))
    spaced = [
        Report(
            "a",
            Source.CITIZEN,
            RoadCondition.IMPASSABLE,
            NOW - timedelta(hours=2),
            reporter="ua",
            source_key="ip",
            account_age=old,
        ),
        Report(
            "b",
            Source.CITIZEN,
            RoadCondition.IMPASSABLE,
            NOW,
            reporter="ub",
            source_key="ip",
            account_age=old,
        ),
    ]
    assert assess(MIDDLE, NOW, reports=spaced, params=late).inputs["citizens_counted"] == 2
    assert assess(MIDDLE, NOW, reports=spaced, params=params).inputs["citizens_counted"] == 1


def test_addresses_and_devices_are_stored_as_keyed_hashes_only() -> None:
    hashed = keyed_hash("203.0.113.50", "address")
    assert hashed is not None and len(hashed) == 64 and int(hashed, 16) >= 0
    assert keyed_hash("203.0.113.50", "address") == hashed  # stable across processes
    assert keyed_hash("203.0.113.50", "device") != hashed  # kinds never collide
    assert keyed_hash(None, "device") is None and keyed_hash("  ", "device") is None


@pytest.mark.asyncio
async def test_forwarded_for_is_ignored_unless_a_proxy_is_trusted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _live_service(monkeypatch, MAIN_NODES, MAIN_WAYS)
    monkeypatch.setattr(settings, "trusted_proxy_hops", 0)
    async with _client() as client:
        for n in range(3):  # a caller inventing addresses gets nowhere
            assert await _post(client, uuid.uuid4(), address=f"10.0.0.{n}") == 201
    board = service.evidence_board
    keys = {item.source_key for item in board.repository.items}  # type: ignore[attr-defined]
    assert len(keys) == 1


# --------------------------------------------------------------------- 1b: rate limits


@pytest.mark.asyncio
async def test_reports_are_limited_per_account_and_per_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _live_service(monkeypatch, MAIN_NODES, MAIN_WAYS)
    monkeypatch.setattr(settings, "reports_per_account", 3)
    monkeypatch.setattr(settings, "reports_per_address", 5)
    limiter = MemoryRateLimiter()
    app.dependency_overrides[get_report_limiter] = lambda: limiter
    async with _client() as client:
        alice = uuid.uuid4()
        codes = [await _post(client, alice, address=f"198.51.100.{n}") for n in range(1, 5)]
        assert codes == [201, 201, 201, 429]  # the account limit, across addresses

        _as(alice, SETTLED)
        refused = await client.post(
            URL,
            json={"road_segment_id": MIDDLE, "condition": "IMPASSABLE"},
            headers={"X-Forwarded-For": "198.51.100.99"},
        )
        assert refused.status_code == 429
        assert refused.json()["detail"]["code"] == "RATE_LIMITED"
        assert refused.json()["detail"]["scope"] == "account"
        assert int(refused.headers["Retry-After"]) > 0

        # Different accounts, one address: the address limit.
        codes = [await _post(client, uuid.uuid4(), address="203.0.113.7") for _ in range(6)]
        assert codes == [201] * 5 + [429]
        # Anonymous requests are limited by address too.
        codes = [await _post(client, None, address="203.0.113.8") for _ in range(6)]
        assert codes == [201] * 5 + [429]


@pytest.mark.asyncio
async def test_the_redis_limiter_is_shared_and_fails_closed() -> None:
    url = os.environ.get("REDIS_TEST_URL")
    if not url:
        pytest.skip("REDIS_TEST_URL is not set")
    import redis.asyncio as redis

    client = redis.from_url(url)  # type: ignore[no-untyped-call]
    key = f"test-{uuid.uuid4()}"
    try:
        one = RedisRateLimiter(client, prefix="civix:test-rate")
        two = RedisRateLimiter(client, prefix="civix:test-rate")  # another API process
        assert [await one.hit(key, 2, 60), await two.hit(key, 2, 60)] == [None, None]
        retry = await one.hit(key, 2, 60)
        assert retry is not None and 0 < retry <= 60
    finally:
        await client.delete(f"civix:test-rate:{key}")
        await client.aclose()

    dead = RedisRateLimiter(redis.from_url("redis://127.0.0.1:1/0"))  # type: ignore[no-untyped-call]
    with pytest.raises(RateLimiterUnavailable):
        await dead.hit("x", 1, 60)


@pytest.mark.asyncio
async def test_reports_are_refused_not_waved_through_when_the_limiter_is_down(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _live_service(monkeypatch, MAIN_NODES, MAIN_WAYS)

    class Down:
        async def hit(self, key: str, limit: int, window_seconds: int) -> int | None:
            raise RateLimiterUnavailable("down")

    app.dependency_overrides[get_report_limiter] = lambda: Down()
    async with _client() as client:
        _as(uuid.uuid4(), SETTLED)
        response = await client.post(URL, json={"road_segment_id": MIDDLE, "condition": "DRY"})
    assert response.status_code in {422, 503}
    async with _client() as client:
        response = await client.post(
            URL, json={"road_segment_id": MIDDLE, "condition": "IMPASSABLE"}
        )
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "REPORTS_UNAVAILABLE"
