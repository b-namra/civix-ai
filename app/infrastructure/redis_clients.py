"""Redis clients for work done while a web request waits, and for long-lived listeners.

A Redis that refuses connections fails at once, but one that accepts the connection
and then never answers (a hung server, a dropped network path) would make a request
wait until it came back: redis-py has no connect or read timeout by default, and it
retries a timed-out call three times with a growing pause.

``request_client`` gives up after ``REDIS_REQUEST_TIMEOUT_SECONDS`` (1 s) to connect
and the same to read, and doesn't retry, so the caller's own "Redis is down" answer
comes within about a second. ``listener_client`` is for pub/sub listeners, which
wait for messages for as long as there are none: it has the connect timeout but no
read timeout. The Celery worker keeps its own connection settings.
"""

from __future__ import annotations

from typing import Any

from app.infrastructure.config import settings


def request_client(url: str, **options: Any) -> Any:
    """A client whose calls give up quickly when Redis doesn't answer."""
    import redis.asyncio as redis
    from redis.asyncio.retry import Retry
    from redis.backoff import NoBackoff

    timeout = settings.redis_request_timeout_seconds
    return redis.from_url(  # type: ignore[no-untyped-call]
        url,
        socket_connect_timeout=timeout,
        socket_timeout=timeout,
        retry=Retry(NoBackoff(), 0),
        **options,
    )


def listener_client(url: str, **options: Any) -> Any:
    """A client for pub/sub listeners: a connect timeout, but it may wait to read."""
    import redis.asyncio as redis

    return redis.from_url(  # type: ignore[no-untyped-call]
        url,
        socket_connect_timeout=settings.redis_request_timeout_seconds,
        socket_keepalive=True,
        **options,
    )


__all__ = ["listener_client", "request_client"]
