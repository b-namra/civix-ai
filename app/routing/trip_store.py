"""Where planned routes and open trips live: Redis in live mode, memory for the demo.

Open trips used to sit in one API process's memory, so a restart lost them and
a second worker couldn't see them. Now every route and trip is a JSON value in
Redis with an expiry:

* ``civix:route:{id}``  a planned route (kept ``stored_route_hours``)
* ``civix:trip:{id}``   an open trip (kept ``live_trip_idle_minutes`` after it
  was last seen; an open event stream keeps it alive)
* ``civix:trips``       the set of open trip IDs, for the background checker
* ``civix:trip:{id}:lock``   a short lock, so two workers never change one trip
  at the same time
* ``civix:trip:{id}:events`` a pub/sub channel; each message is the trip's new
  revision, and every worker's event streams for that trip wake up

The memory store keeps the same behaviour (values are stored encoded, so a
change that isn't saved is lost in tests too, as it would be with Redis).
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import enum
import json
import secrets
import time
import types
import typing
from collections import OrderedDict
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import datetime
from functools import cache
from typing import Any, Protocol, Union, get_args, get_origin, get_type_hints

from app.infrastructure.config import settings
from app.routing.network import RoutingError
from app.routing.types import CalculatedRoute

if typing.TYPE_CHECKING:
    from app.routing.live import Trip

MAX_MEMORY_ROUTES = 1_000
MAX_MEMORY_TRIPS = 2_000
LOCK_SECONDS = 30.0
LOCK_WAIT_SECONDS = 10.0
UNAVAILABLE = "TRIP_STORE_UNAVAILABLE"


#: ``await wait(timeout)``: the trip's new revision, or ``None`` after ``timeout``
#: seconds with no change.
Waiter = Callable[[float], Awaitable[int | None]]


class TripLockTimeout(RoutingError):
    def __init__(self) -> None:
        super().__init__("TRIP_BUSY", "This trip is being updated. Try again in a moment.")


# ---------------------------------------------------------------------- codec


@cache
def _hints(cls: type) -> dict[str, Any]:
    return get_type_hints(cls)


def encode(value: Any) -> Any:
    """Dataclasses, enums, datetimes, sets and tuples to plain JSON values."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: encode(getattr(value, f.name)) for f in dataclasses.fields(value) if f.init}
    if isinstance(value, enum.Enum):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): encode(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        items = [encode(v) for v in value]
        return sorted(items) if isinstance(value, set | frozenset) else items
    return value


def decode(kind: Any, value: Any) -> Any:
    """The reverse of :func:`encode`, guided by type hints."""
    if value is None:
        return None
    origin = get_origin(kind)
    if origin in (Union, types.UnionType):
        options = [arg for arg in get_args(kind) if arg is not type(None)]
        return decode(options[0], value) if len(options) == 1 else value
    if origin in (list, set, frozenset):
        (inner,) = get_args(kind) or (Any,)
        return origin(decode(inner, item) for item in value)
    if origin is tuple:
        args = get_args(kind)
        inner = args[0] if args else Any
        return tuple(decode(inner, item) for item in value)
    if origin is dict:
        _, inner = get_args(kind) or (Any, Any)
        return {k: decode(inner, v) for k, v in value.items()}
    if kind is Any or kind is object:
        return value
    if isinstance(kind, type):
        if dataclasses.is_dataclass(kind):
            hints = _hints(kind)
            return kind(
                **{
                    f.name: decode(hints[f.name], value[f.name])
                    for f in dataclasses.fields(kind)
                    if f.init and f.name in value
                }
            )
        if issubclass(kind, enum.Enum):
            return kind(value)
        if kind is datetime:
            return datetime.fromisoformat(value)
        if kind is float:
            return float(value)
    return value


def dumps(value: Any) -> str:
    return json.dumps(encode(value), separators=(",", ":"))


def load_route(text: str) -> CalculatedRoute:
    return typing.cast(CalculatedRoute, decode(CalculatedRoute, json.loads(text)))


def load_trip(text: str) -> Trip:
    from app.routing.live import Trip

    return typing.cast("Trip", decode(Trip, json.loads(text)))


# ---------------------------------------------------------------------- protocol


class TripStore(Protocol):
    async def put_route(self, route: CalculatedRoute) -> None: ...

    async def get_route(self, route_id: str) -> CalculatedRoute | None: ...

    async def put_trip(self, trip: Trip) -> None: ...

    async def get_trip(self, trip_id: str) -> Trip | None: ...

    async def trip_ids(self) -> list[str]: ...

    async def touch(self, trip_id: str) -> None: ...

    def lock(
        self, trip_id: str, *, wait: bool = True
    ) -> contextlib.AbstractAsyncContextManager[bool]: ...

    async def publish(self, trip_id: str, revision: int) -> None: ...

    def subscribe(self, trip_id: str) -> contextlib.AbstractAsyncContextManager[Waiter]: ...

    async def close(self) -> None: ...


def _trip_seconds() -> float:
    return settings.live_trip_idle_minutes * 60


def _route_seconds() -> float:
    return settings.stored_route_hours * 3600


# ---------------------------------------------------------------------- memory


class MemoryTripStore:
    """One process only: the demo map and unit tests."""

    def __init__(self) -> None:
        self._routes: OrderedDict[str, str] = OrderedDict()
        self._trips: OrderedDict[str, tuple[str, float]] = OrderedDict()
        self._locks: dict[str, asyncio.Lock] = {}
        self._listeners: dict[str, set[asyncio.Queue[int]]] = {}

    async def put_route(self, route: CalculatedRoute) -> None:
        self._routes[route.id] = dumps(route)
        self._routes.move_to_end(route.id)
        while len(self._routes) > MAX_MEMORY_ROUTES:
            self._routes.popitem(last=False)

    async def get_route(self, route_id: str) -> CalculatedRoute | None:
        text = self._routes.get(route_id)
        return load_route(text) if text else None

    def _alive(self, trip_id: str) -> bool:
        found = self._trips.get(trip_id)
        if found is None:
            return False
        if time.monotonic() > found[1] and not self._listeners.get(trip_id):
            del self._trips[trip_id]
            return False
        return True

    async def put_trip(self, trip: Trip) -> None:
        self._trips[trip.id] = (dumps(trip), time.monotonic() + _trip_seconds())
        self._trips.move_to_end(trip.id)
        while len(self._trips) > MAX_MEMORY_TRIPS:
            self._trips.popitem(last=False)

    async def get_trip(self, trip_id: str) -> Trip | None:
        return load_trip(self._trips[trip_id][0]) if self._alive(trip_id) else None

    async def trip_ids(self) -> list[str]:
        return [trip_id for trip_id in list(self._trips) if self._alive(trip_id)]

    async def touch(self, trip_id: str) -> None:
        if self._alive(trip_id):
            text, _ = self._trips[trip_id]
            self._trips[trip_id] = (text, time.monotonic() + _trip_seconds())

    @contextlib.asynccontextmanager
    async def lock(self, trip_id: str, *, wait: bool = True) -> AsyncIterator[bool]:
        lock = self._locks.setdefault(trip_id, asyncio.Lock())
        if not wait and lock.locked():
            yield False
            return
        try:
            await asyncio.wait_for(lock.acquire(), LOCK_WAIT_SECONDS)
        except TimeoutError as exc:
            raise TripLockTimeout() from exc
        try:
            yield True
        finally:
            lock.release()

    async def publish(self, trip_id: str, revision: int) -> None:
        for queue in list(self._listeners.get(trip_id, ())):
            if queue.empty():
                queue.put_nowait(revision)

    @contextlib.asynccontextmanager
    async def subscribe(self, trip_id: str) -> AsyncIterator[Waiter]:
        queue: asyncio.Queue[int] = asyncio.Queue(maxsize=1)
        self._listeners.setdefault(trip_id, set()).add(queue)

        async def wait(timeout: float) -> int | None:
            try:
                return await asyncio.wait_for(queue.get(), timeout)
            except TimeoutError:
                return None

        try:
            yield wait
        finally:
            self._listeners[trip_id].discard(queue)

    async def close(self) -> None:
        return None


# ---------------------------------------------------------------------- redis

_RELEASE = """
if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) end
return 0
"""


class RedisTripStore:
    """Shared by every API worker; survives restarts of the API."""

    def __init__(
        self, url: str | None = None, *, prefix: str = "civix", client: Any = None
    ) -> None:
        import redis.asyncio as redis

        self._client = client or redis.from_url(  # type: ignore[no-untyped-call]
            url or settings.redis_url,
            decode_responses=True,
            socket_connect_timeout=3,
            socket_timeout=10,
        )
        self.prefix = prefix

    def _key(self, *parts: str) -> str:
        return ":".join((self.prefix, *parts))

    @contextlib.asynccontextmanager
    async def _redis(self) -> AsyncIterator[Any]:
        from redis.exceptions import ConnectionError as RedisConnectionError
        from redis.exceptions import TimeoutError as RedisTimeoutError

        try:
            yield self._client
        except (RedisConnectionError, RedisTimeoutError, OSError) as exc:
            raise RoutingError(
                UNAVAILABLE, "Open trips can't be reached right now. Try again shortly."
            ) from exc

    async def put_route(self, route: CalculatedRoute) -> None:
        async with self._redis() as r:
            await r.set(self._key("route", route.id), dumps(route), ex=int(_route_seconds()))

    async def get_route(self, route_id: str) -> CalculatedRoute | None:
        async with self._redis() as r:
            text = await r.get(self._key("route", route_id))
        return load_route(text) if text else None

    async def put_trip(self, trip: Trip) -> None:
        async with self._redis() as r:
            pipe = r.pipeline(transaction=True)
            pipe.set(self._key("trip", trip.id), dumps(trip), ex=int(_trip_seconds()))
            pipe.sadd(self._key("trips"), trip.id)
            await pipe.execute()

    async def get_trip(self, trip_id: str) -> Trip | None:
        async with self._redis() as r:
            text = await r.get(self._key("trip", trip_id))
        return load_trip(text) if text else None

    async def trip_ids(self) -> list[str]:
        async with self._redis() as r:
            ids = sorted(await r.smembers(self._key("trips")))
            alive = [i for i in ids if await r.exists(self._key("trip", i))]
            gone = sorted(set(ids) - set(alive))
            if gone:  # expired trips leave the set too
                await r.srem(self._key("trips"), *gone)
            return alive

    async def touch(self, trip_id: str) -> None:
        async with self._redis() as r:
            await r.expire(self._key("trip", trip_id), int(_trip_seconds()))

    @contextlib.asynccontextmanager
    async def lock(self, trip_id: str, *, wait: bool = True) -> AsyncIterator[bool]:
        key, token = self._key("trip", trip_id, "lock"), secrets.token_hex(8)
        deadline = time.monotonic() + LOCK_WAIT_SECONDS
        async with self._redis() as r:
            while not await r.set(key, token, nx=True, px=int(LOCK_SECONDS * 1000)):
                if not wait:
                    yield False
                    return
                if time.monotonic() > deadline:
                    raise TripLockTimeout()
                await asyncio.sleep(0.05)
        try:
            yield True
        finally:
            async with self._redis() as r:
                await r.eval(_RELEASE, 1, key, token)

    async def publish(self, trip_id: str, revision: int) -> None:
        async with self._redis() as r:
            await r.publish(self._key("trip", trip_id, "events"), str(revision))

    @contextlib.asynccontextmanager
    async def subscribe(self, trip_id: str) -> AsyncIterator[Waiter]:
        async with self._redis() as r:
            pubsub = r.pubsub(ignore_subscribe_messages=True)
            await pubsub.subscribe(self._key("trip", trip_id, "events"))

        async def wait(timeout: float) -> int | None:
            deadline = time.monotonic() + timeout
            while (left := deadline - time.monotonic()) > 0:
                async with self._redis():
                    # None also comes back for subscribe confirmations; keep waiting.
                    message = await pubsub.get_message(timeout=left)
                if message is not None and message.get("type") == "message":
                    return int(message["data"])
            return None

        try:
            yield wait
        finally:
            with contextlib.suppress(Exception):
                await pubsub.unsubscribe()
                await pubsub.aclose()

    async def close(self) -> None:
        await self._client.aclose()
