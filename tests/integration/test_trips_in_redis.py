"""Open trips live in Redis: restart, expiry, other processes, and a clear failure."""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.api.main import app
from app.domain.enums import RoutingMode
from app.infrastructure.config import settings
from app.routing import service as routing_service
from app.routing.engine import NetworkRoutingEngine
from app.routing.live import Blockage, Proposal, Trip
from app.routing.service import RoutingService, default_trip_store
from app.routing.trip_store import RedisTripStore, TripStoreError, trip_from_json, trip_to_json
from app.routing.types import RoutePoint
from tests.unit.test_road_network import MAIN_NODES, MAIN_WAYS, _network, _pt

REDIS_URL = os.environ.get("REDIS_TEST_URL")
pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(not REDIS_URL, reason="REDIS_TEST_URL is not set"),
]

FROM, TO = _pt(85.3005), _pt(85.3055)
TRIP = {
    "origin": {"lat": 27.7, "lon": 85.3005},
    "destination": {"lat": 27.7, "lon": 85.3055},
    "vehicle": "CAR",
    "mode": "FASTEST",
}


@pytest_asyncio.fixture
async def redis_url() -> AsyncIterator[str]:
    import redis.asyncio as redis

    assert REDIS_URL
    client = redis.from_url(REDIS_URL, decode_responses=True)
    await client.flushdb()
    yield REDIS_URL
    await client.flushdb()
    await client.aclose()


def _service(store: RedisTripStore) -> RoutingService:
    return RoutingService(NetworkRoutingEngine(_network(MAIN_NODES, MAIN_WAYS)), trip_store=store)


async def _planned(service: RoutingService) -> Trip:
    route = await service.plan(FROM, TO, RoutingMode.FASTEST)
    return await service.live.open(route)


async def test_a_trip_survives_a_restart_exactly(redis_url: str) -> None:
    first = _service(RedisTripStore.from_url(redis_url, 600))
    trip = await _planned(first)
    now = datetime.now(UTC)
    trip.position, trip.position_at, trip.position_progress_s = RoutePoint(27.7, 85.302), now, 40.0
    trip.state = "BLOCKED_AHEAD"
    trip.blockage = Blockage(
        "Main Road", "Main Road ahead is closed.", "FLOOD", "CLOSED", "u1", now, "s1", 12.5
    )
    trip.proposal = Proposal(
        id="p1",
        kind="BLOCKED_AHEAD",
        message="Here is a new route.",
        created_at=now,
        signature="blocked:u1",
        blockage=trip.blockage,
        route=trip.route,
        old_eta=now,
        new_eta=now,
        old_remaining_s=100.0,
        new_remaining_s=140.0,
    )
    trip.kept.add("faster:3")
    trip.revision = 7
    await first.live.save(trip)

    restarted = _service(RedisTripStore.from_url(redis_url, 600))  # a new process: no memory
    loaded = await restarted.live.get(trip.id)
    assert loaded is not None
    assert (loaded.route, loaded.position, loaded.blockage, loaded.proposal) == (
        trip.route,
        trip.position,
        trip.blockage,
        trip.proposal,
    )
    assert (loaded.state, loaded.revision, loaded.kept) == ("BLOCKED_AHEAD", 7, {"faster:3"})
    assert trip_from_json(trip_to_json(loaded)).route == trip.route


async def test_the_api_serves_a_trip_after_the_server_restarts(
    redis_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "routing_demo_mode", False)
    before = _service(RedisTripStore.from_url(redis_url, 600))
    monkeypatch.setattr(routing_service, "_service", before)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        planned = (await client.post("/api/v1/routes/plan", json=TRIP)).json()
        opened = await client.get(f"/api/v1/routes/{planned['id']}/live")
        assert opened.status_code == 200

        after = _service(RedisTripStore.from_url(redis_url, 600))
        assert planned["id"] not in after.routes  # this process never planned it
        monkeypatch.setattr(routing_service, "_service", after)
        again = await client.get(f"/api/v1/routes/{planned['id']}/live")
        assert again.status_code == 200
        assert again.json()["route_id"] == planned["id"]
        position = await client.post(
            f"/api/v1/routes/{planned['id']}/position", json={"lat": 27.7, "lon": 85.302}
        )
        assert position.status_code == 200
    # Nothing about the trip is held in the service object itself.
    assert not hasattr(after.live, "trips")
    saved = await RedisTripStore.from_url(redis_url, 600).get(planned["id"])
    assert saved is not None and saved.position is not None


async def test_idle_trips_expire_in_redis(redis_url: str) -> None:
    store = RedisTripStore.from_url(redis_url, 600)
    service = _service(store)
    trip = await _planned(service)
    assert 0 < await store.client.ttl(store.prefix + trip.id) <= 600
    short = RedisTripStore.from_url(redis_url, 1)
    await short.save(trip)
    await asyncio.sleep(1.5)
    assert await short.get(trip.id) is None
    assert trip.id not in await short.ids()


async def test_a_change_in_one_process_wakes_a_listener_in_another(redis_url: str) -> None:
    writer = _service(RedisTripStore.from_url(redis_url, 600))
    reader = _service(RedisTripStore.from_url(redis_url, 600))
    trip = await _planned(writer)
    queue = reader.live.subscribe(trip.id)
    reader.live.start()
    try:
        await asyncio.sleep(0.3)  # let the subscriber attach
        trip.bump()
        await writer.live.save(trip)
        revision = await asyncio.wait_for(queue.get(), timeout=3)
        assert revision == trip.revision
    finally:
        reader.live.stop()
        reader.live.unsubscribe(trip.id, queue)


async def test_when_redis_is_down_the_api_says_so_instead_of_using_memory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "routing_demo_mode", False)
    broken = _service(RedisTripStore.from_url("redis://localhost:1/0", 600))
    monkeypatch.setattr(routing_service, "_service", broken)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        planned = (await client.post("/api/v1/routes/plan", json=TRIP)).json()  # needs no trips
        down = await client.get(f"/api/v1/routes/{planned['id']}/live")
    assert down.status_code == 503
    assert down.json()["detail"]["code"] == "TRIP_STORE_UNAVAILABLE"
    with pytest.raises(TripStoreError):
        await broken.live.get("anything")


async def test_the_real_app_is_configured_for_redis(monkeypatch: pytest.MonkeyPatch) -> None:
    assert type(settings).model_fields["trip_store"].default == "redis"
    monkeypatch.setattr(settings, "trip_store", "redis")
    assert isinstance(default_trip_store(), RedisTripStore)
