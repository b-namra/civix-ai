"""Live alerts for open apps, on the same Server-Sent Events pattern as live trips.

The alert job (in the worker) publishes each delivered alert on a Redis channel, the
same way the trip store tells API processes about trip changes. Every API process
listens and hands the alert to its open streams:

* ``GET /alerts/events``: the signed-in person's own stream;
* ``GET /routes/{trip_id}/events``: the existing trip stream also gets an
  ``alert`` event when the alert is about that trip.

With ``alert_stream_store=memory`` the hub only reaches streams in the same process.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from typing import Any

from app.infrastructure.config import settings

logger = logging.getLogger(__name__)

CHANNEL = "civix:alerts"


class AlertHub:
    def __init__(self, client: Any | None = None, listen_client: Any | None = None) -> None:
        #: A redis.asyncio client for publishing (short timeouts), or None to stay in
        #: this process.
        self.client = client
        #: For the long-lived listener, which may wait for messages without a timeout.
        self.listen_client = listen_client or client
        self._users: dict[str, set[asyncio.Queue[dict[str, Any]]]] = {}
        self._trips: dict[str, set[asyncio.Queue[dict[str, Any]]]] = {}
        self._listener: asyncio.Task[None] | None = None

    # ------------------------------------------------------------------ streams

    def subscribe(self, *, user_id: str | None = None, trip_id: str | None = None) -> Any:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=50)
        if user_id:
            self._users.setdefault(user_id, set()).add(queue)
        if trip_id:
            self._trips.setdefault(trip_id, set()).add(queue)
        self.start()
        return queue

    def unsubscribe(self, queue: Any) -> None:
        for table in (self._users, self._trips):
            for key in [k for k, queues in table.items() if queue in queues]:
                table[key].discard(queue)
                if not table[key]:
                    del table[key]

    def _wake(self, event: dict[str, Any]) -> None:
        targets: set[asyncio.Queue[dict[str, Any]]] = set()
        targets |= self._users.get(str(event.get("user_id")), set())
        if event.get("trip_id"):
            targets |= self._trips.get(str(event["trip_id"]), set())
        for queue in targets:
            with contextlib.suppress(asyncio.QueueFull):  # a stuck stream loses old alerts
                queue.put_nowait(event)

    # ------------------------------------------------------------------ publishing

    async def publish(self, event: dict[str, Any]) -> None:
        """``event``: {"user_id", "trip_id" (or None), "alert": the alert as JSON}."""
        if self.client is None:
            self._wake(event)
            return
        try:
            await self.client.publish(CHANNEL, json.dumps(event, default=str))
        except Exception:  # the alert is stored and listed; only the live copy is lost
            logger.warning("Live alert not published", exc_info=True)

    def start(self) -> None:
        if self.client is None or self._listener is not None:
            return
        try:
            self._listener = asyncio.get_running_loop().create_task(self._listen())
        except RuntimeError:
            self._listener = None

    def stop(self) -> None:
        if self._listener is not None:
            self._listener.cancel()
            self._listener = None

    async def _listen(self) -> None:
        while True:
            pubsub = self.listen_client.pubsub()  # type: ignore[union-attr]
            try:
                await pubsub.subscribe(CHANNEL)
                async for message in pubsub.listen():
                    if message.get("type") != "message":
                        continue
                    try:
                        self._wake(json.loads(message["data"]))
                    except (ValueError, TypeError):
                        continue
            except asyncio.CancelledError:
                with contextlib.suppress(Exception):
                    await pubsub.aclose()
                raise
            except Exception:
                logger.warning("Alert listener lost Redis; retrying", exc_info=True)
                await asyncio.sleep(2.0)


def build_hub() -> AlertHub:
    if settings.alert_stream_store == "memory":
        return AlertHub()
    from app.infrastructure.redis_clients import listener_client, request_client

    return AlertHub(
        request_client(settings.redis_url, decode_responses=True),
        listen_client=listener_client(settings.redis_url, decode_responses=True),
    )


_hub: AlertHub | None = None


def get_hub() -> AlertHub:
    global _hub
    if _hub is None:
        _hub = build_hub()
    return _hub


def sse(event: str, data: Any, event_id: str | None = None) -> str:
    """One Server-Sent Event, in the format the trip stream uses."""
    head = f"event: {event}\n" + (f"id: {event_id}\n" if event_id else "")
    return head + f"data: {json.dumps(data, default=str, ensure_ascii=False)}\n\n"
