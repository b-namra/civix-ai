"""A Redis that accepts the connection but never answers must not hang a request:
the rate limiter, the trip store and live alerts give up within about a second and
answer as they do when Redis is down. Listeners keep waiting for messages."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from typing import Any

import pytest
import pytest_asyncio

from app.alerts.live import AlertHub
from app.infrastructure.config import settings
from app.infrastructure.redis_clients import listener_client, request_client
from app.roadevidence.reporting import (
    RateLimiterUnavailable,
    RedisRateLimiter,
    check_report_limits,
)
from app.routing.trip_store import RedisTripStore, TripStoreError

pytestmark = pytest.mark.asyncio

#: Well within a request's patience, and far shorter than "until Redis comes back".
QUICK = 3.0


@pytest_asyncio.fixture
async def silent_redis(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[str]:
    """A server that accepts connections and reads, but never writes a byte back."""
    held: list[asyncio.StreamWriter] = []

    async def swallow(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        held.append(writer)
        while await reader.read(1024):
            pass

    server = await asyncio.start_server(swallow, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    monkeypatch.setattr(settings, "redis_request_timeout_seconds", 0.5)
    try:
        yield f"redis://127.0.0.1:{port}/0"
    finally:
        for writer in held:
            writer.close()
        server.close()
        await server.wait_closed()


async def _timed(call: Any) -> float:
    start = time.monotonic()
    await call
    return time.monotonic() - start


async def test_the_report_limiter_answers_unavailable_instead_of_hanging(
    silent_redis: str,
) -> None:
    limiter = RedisRateLimiter.from_url(silent_redis)

    async def hit() -> None:
        with pytest.raises(RateLimiterUnavailable):
            await check_report_limits(limiter, account="a", source_key="b")

    assert await asyncio.wait_for(_timed(hit()), timeout=QUICK * 2) < QUICK


async def test_the_trip_store_answers_unavailable_instead_of_hanging(silent_redis: str) -> None:
    store = RedisTripStore.from_url(silent_redis, idle_seconds=60)

    async def get() -> None:
        with pytest.raises(TripStoreError):
            await store.get("trip-1")

    assert await asyncio.wait_for(_timed(get()), timeout=QUICK * 2) < QUICK


async def test_a_live_alert_publish_gives_up_quickly(silent_redis: str) -> None:
    hub = AlertHub(
        request_client(silent_redis, decode_responses=True),
        listen_client=listener_client(silent_redis, decode_responses=True),
    )
    # The alert is already stored; only the live copy is lost, and the caller goes on.
    elapsed = await asyncio.wait_for(
        _timed(hub.publish({"user_id": "u", "trip_id": None, "alert": {}})), timeout=QUICK * 2
    )
    assert elapsed < QUICK


async def test_listeners_keep_waiting_for_messages() -> None:
    client = listener_client("redis://127.0.0.1:6379/0")
    kwargs = client.connection_pool.connection_kwargs
    assert kwargs.get("socket_timeout") is None  # waits as long as there are no messages
    assert kwargs.get("socket_connect_timeout") == settings.redis_request_timeout_seconds
    request = request_client("redis://127.0.0.1:6379/0").connection_pool.connection_kwargs
    assert request["socket_timeout"] == settings.redis_request_timeout_seconds
    store = RedisTripStore.from_url("redis://127.0.0.1:6379/0", idle_seconds=60)
    assert store.listen_client is not store.client
    assert store.listen_client.connection_pool.connection_kwargs.get("socket_timeout") is None
