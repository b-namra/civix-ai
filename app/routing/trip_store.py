"""Where open trips live: Redis in the real app, memory only in tests.

A trip is the live state of one journey (its route, where the traveller is, any
warning or reroute offer). The API process keeps no registry of its own: every
request loads the trip from the store, changes it, and saves it back, so a
restart, or a second API process, sees the same trips.

Stored as JSON (never pickle: anything that can write to Redis must not be able to
make this process run code). A trip is dropped after ``live_trip_idle_minutes``
without activity, using Redis' own expiry.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import json
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import datetime
from enum import Enum
from typing import Any, Protocol

from app.domain.enums import RoutingMode, Vehicle
from app.routing.types import CalculatedRoute, RouteExplanation, RoutePoint, TopologyEdge

logger = logging.getLogger(__name__)

KEY_PREFIX = "civix:trip:"
CHANNEL = "civix:trip-events"

Notify = Callable[[str, int], Awaitable[None]]


class TripStoreError(RuntimeError):
    """The trip store (Redis) could not be reached. Never hidden by falling back to memory."""


# ------------------------------------------------------------------ JSON encoding


def _enc(value: Any) -> Any:
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: _enc(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return {"$dt": value.isoformat()}
    if isinstance(value, list | tuple | set | frozenset):
        return [_enc(item) for item in value]
    if isinstance(value, dict):
        return {key: _enc(item) for key, item in value.items()}
    return value


def _hook(obj: dict[str, Any]) -> Any:
    if len(obj) == 1 and "$dt" in obj:
        return datetime.fromisoformat(obj["$dt"])
    return obj


def _point(raw: dict[str, Any] | None) -> RoutePoint | None:
    return None if raw is None else RoutePoint(raw["latitude"], raw["longitude"])


def _edge(raw: dict[str, Any]) -> TopologyEdge:
    return TopologyEdge(
        **{
            **raw,
            "geometry": tuple(_point(p) for p in raw["geometry"]),
            "osm_way_ids": tuple(raw.get("osm_way_ids", ())),
        }
    )


def route_from_dict(raw: dict[str, Any]) -> CalculatedRoute:
    return CalculatedRoute(
        **{
            **raw,
            "mode": RoutingMode(raw["mode"]),
            "vehicle": Vehicle(raw["vehicle"]),
            "origin": _point(raw["origin"]),
            "destination": _point(raw["destination"]),
            "snapped_origin": _point(raw["snapped_origin"]),
            "snapped_destination": _point(raw["snapped_destination"]),
            "edges": [_edge(e) for e in raw["edges"]],
            "coordinates": [_point(p) for p in raw["coordinates"]],
            "explanation": [RouteExplanation(**e) for e in raw["explanation"]],
            # JSON has no tuples: give the spans back as (low, high), as they were saved.
            "edge_span": [tuple(span) for span in raw.get("edge_span", [])],
        }
    )


def trip_to_json(trip: Any) -> str:
    """Everything that is state; not the per-process wake-up queues."""
    state = {
        f.name: _enc(getattr(trip, f.name))
        for f in dataclasses.fields(trip)
        if f.name not in {"queues", "last_seen"}
    }
    return json.dumps(state, separators=(",", ":"))


def trip_from_json(text: str) -> Any:
    from app.routing.live import Blockage, Proposal, Trip

    raw = json.loads(text, object_hook=_hook)

    def blockage(item: dict[str, Any] | None) -> Blockage | None:
        return None if item is None else Blockage(**item)

    def proposal(item: dict[str, Any] | None) -> Proposal | None:
        if item is None:
            return None
        return Proposal(
            **{
                **item,
                "blockage": blockage(item["blockage"]),
                "route": None if item["route"] is None else route_from_dict(item["route"]),
            }
        )

    return Trip(
        **{
            **raw,
            "route": route_from_dict(raw["route"]),
            "position": _point(raw["position"]),
            "blockage": blockage(raw["blockage"]),
            "proposal": proposal(raw["proposal"]),
            "kept": set(raw["kept"]),
        }
    )


# ------------------------------------------------------------------ the stores


class TripStore(Protocol):
    async def get(self, trip_id: str) -> Any | None: ...
    async def save(self, trip: Any) -> None: ...
    async def touch(self, trip_id: str) -> None: ...
    async def ids(self) -> list[str]: ...
    async def publish(self, trip_id: str, revision: int) -> None: ...
    async def listen(self, notify: Notify) -> None: ...


class InMemoryTripStore:
    """For tests and tools only. The real app uses :class:`RedisTripStore`."""

    def __init__(self, idle_seconds: float = 6 * 3600) -> None:
        self.idle_seconds = idle_seconds
        self._data: dict[str, tuple[str, float]] = {}
        self._listeners: list[Notify] = []

    def _live(self) -> None:
        now = time.monotonic()
        for key in [k for k, (_, seen) in self._data.items() if now - seen > self.idle_seconds]:
            del self._data[key]

    async def get(self, trip_id: str) -> Any | None:
        self._live()
        entry = self._data.get(trip_id)
        return None if entry is None else trip_from_json(entry[0])

    async def save(self, trip: Any) -> None:
        self._data[trip.id] = (trip_to_json(trip), time.monotonic())

    async def touch(self, trip_id: str) -> None:
        if trip_id in self._data:
            self._data[trip_id] = (self._data[trip_id][0], time.monotonic())

    async def ids(self) -> list[str]:
        self._live()
        return list(self._data)

    async def publish(self, trip_id: str, revision: int) -> None:
        for notify in list(self._listeners):
            await notify(trip_id, revision)

    async def listen(self, notify: Notify) -> None:
        self._listeners.append(notify)


class RedisTripStore:
    """Trips as JSON strings in Redis, expiring after ``idle_seconds`` without activity."""

    def __init__(
        self,
        client: Any,
        idle_seconds: float,
        prefix: str = KEY_PREFIX,
        listen_client: Any | None = None,
    ) -> None:
        #: For calls made while a request waits (short timeouts).
        self.client = client
        #: For the long-lived listener, which may wait for messages without a timeout.
        self.listen_client = listen_client or client
        self.idle_seconds = max(1, int(idle_seconds))
        self.prefix = prefix

    @classmethod
    def from_url(cls, url: str, idle_seconds: float) -> RedisTripStore:
        from app.infrastructure.redis_clients import listener_client, request_client

        return cls(
            request_client(url, decode_responses=True),
            idle_seconds,
            listen_client=listener_client(url, decode_responses=True),
        )

    async def _do(self, call: Awaitable[Any]) -> Any:
        try:
            return await call
        except Exception as exc:  # redis.RedisError, OSError, timeouts
            raise TripStoreError(f"Trip store unavailable: {exc}") from exc

    async def get(self, trip_id: str) -> Any | None:
        raw = await self._do(self.client.get(self.prefix + trip_id))
        return None if raw is None else trip_from_json(raw)

    async def save(self, trip: Any) -> None:
        await self._do(
            self.client.set(self.prefix + trip.id, trip_to_json(trip), ex=self.idle_seconds)
        )

    async def touch(self, trip_id: str) -> None:
        await self._do(self.client.expire(self.prefix + trip_id, self.idle_seconds))

    async def ids(self) -> list[str]:
        found: list[str] = []
        try:
            async for key in self.client.scan_iter(match=self.prefix + "*", count=500):
                found.append(str(key)[len(self.prefix) :])
        except Exception as exc:
            raise TripStoreError(f"Trip store unavailable: {exc}") from exc
        return found

    async def publish(self, trip_id: str, revision: int) -> None:
        await self._do(self.client.publish(CHANNEL, f"{trip_id}:{revision}"))

    async def listen(self, notify: Notify) -> None:
        """Wake local listeners when another API process changes a trip. Runs until cancelled."""
        while True:
            pubsub = self.listen_client.pubsub()
            try:
                await pubsub.subscribe(CHANNEL)
                async for message in pubsub.listen():
                    if message.get("type") != "message":
                        continue
                    trip_id, _, revision = str(message["data"]).rpartition(":")
                    await notify(trip_id, int(revision or 0))
            except asyncio.CancelledError:
                with contextlib.suppress(Exception):
                    await pubsub.aclose()
                raise
            except Exception:
                logger.warning("Trip event listener lost Redis; retrying", exc_info=True)
                await asyncio.sleep(2.0)
