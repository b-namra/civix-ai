"""Open trips in Redis: shared by two API workers and kept across a restart.

Needs a Redis server at ``REDIS_URL`` (default ``redis://localhost:6379/0``);
skipped without one. Every key uses a fresh prefix and is deleted afterwards.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio

from app.domain.enums import RoutingMode
from app.routing.engine import NetworkRoutingEngine
from app.routing.service import RoutingService
from app.routing.trip_store import RedisTripStore, dumps
from tests.unit.test_road_network import MAIN_NODES, MAIN_WAYS, _main, _network, _segments
from tests.unit.test_time_aware_routing import FROM, TO, FakeUpdates, _effect

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(60)]

URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")


@pytest_asyncio.fixture
async def prefix() -> AsyncIterator[str]:
    import redis.asyncio as redis

    client = redis.from_url(URL, decode_responses=True, socket_connect_timeout=1)
    try:
        await client.ping()
    except Exception:
        await client.aclose()
        pytest.skip("no Redis server")
    name = f"civix-test-{uuid.uuid4().hex[:8]}"
    yield name
    keys = [key async for key in client.scan_iter(f"{name}:*")]
    if keys:
        await client.delete(*keys)
    await client.aclose()


def _worker(prefix: str, updates: FakeUpdates) -> RoutingService:
    network = _network(MAIN_NODES, MAIN_WAYS)
    return RoutingService(
        NetworkRoutingEngine(network),
        updates=updates,  # type: ignore[arg-type]
        trips=RedisTripStore(URL, prefix=prefix),
    )


async def test_two_workers_share_trips_and_a_restart_keeps_them(prefix: str) -> None:
    _, _, bc, _ = _main()
    updates = FakeUpdates()  # both workers read the same official updates (the database)
    first, second = _worker(prefix, updates), _worker(prefix, updates)

    route = await first.plan(FROM, TO, RoutingMode.FASTEST)
    stored = await second.get_route(route.id)
    assert stored is not None and dumps(stored) == dumps(route)  # nothing lost in the round trip

    trip = await first.live.open(route)
    assert await second.trips.trip_ids() == [trip.id]

    # Worker two hears about a closure and warns the trip; worker one's stream sees it.
    async with first.trips.subscribe(trip.id) as wait:
        listening = asyncio.ensure_future(wait(5))
        now = datetime.now(tz=UTC)
        updates.set(_effect(bc, now, now + timedelta(hours=1)))
        await second.live.check_all()
        revision = await asyncio.wait_for(listening, 6)
    seen = await first.live.get(trip.id)
    assert seen is not None and seen.state == "BLOCKED_AHEAD"
    assert revision == seen.revision
    assert seen.proposal is not None and bc not in _segments(seen.proposal.route)

    # A restarted API (a new store and service) still has the trip and can accept.
    restarted = _worker(prefix, updates)
    accepted = await restarted.live.accept(trip.id, seen.proposal.id)
    assert bc not in _segments(accepted.route)
    assert (await first.live.get(trip.id)).route.id == accepted.route.id  # type: ignore[union-attr]

    # The trip expires on its own.
    ttl = await restarted.trips._client.ttl(f"{prefix}:trip:{trip.id}")  # type: ignore[attr-defined]
    assert ttl > 0
    for service in (first, second, restarted):
        await service.trips.close()


async def test_one_change_at_a_time(prefix: str) -> None:
    store = RedisTripStore(URL, prefix=prefix)
    async with store.lock("t1") as got:
        assert got
        async with store.lock("t1", wait=False) as second:
            assert second is False  # another worker skips a trip that is being changed
    async with store.lock("t1", wait=False) as again:
        assert again  # released afterwards
    await store.close()


async def test_a_dead_redis_gives_a_clear_error() -> None:
    from app.routing.network import RoutingError

    store = RedisTripStore("redis://127.0.0.1:1/0")
    with pytest.raises(RoutingError) as caught:
        await store.get_trip("x")
    assert caught.value.code == "TRIP_STORE_UNAVAILABLE"
    await store.close()
