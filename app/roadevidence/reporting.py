"""Guards on citizen road reports: who is reporting from where, and how often.

* :func:`client_address` finds the caller's network address. ``X-Forwarded-For``
  is trusted only for the number of proxies in ``settings.trusted_proxy_hops``;
  by default it is ignored, so a caller cannot invent an address.
* :func:`keyed_hash` turns an address or device id into an HMAC-SHA256 value, so
  the rules can tell "same address" without storing the address itself.
* :class:`RateLimiter` counts reports per account and per address. The Redis one
  is shared by every API process; the memory one is for tests and local tools.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import math
import time
from collections import defaultdict
from functools import lru_cache
from typing import Any, Protocol

from fastapi import Request

from app.infrastructure.config import settings

logger = logging.getLogger(__name__)

#: Used only when ``report_hash_secret`` is unset (local development).
_FALLBACK_SECRET = "civix-report-hash-not-for-production"


def keyed_hash(value: str | None, kind: str) -> str | None:
    """HMAC-SHA256 of ``value`` (an address or device id), or None for no value."""
    if value is None or not value.strip():
        return None
    secret = (settings.report_hash_secret or _FALLBACK_SECRET).encode()
    message = f"{kind}:{value.strip().lower()}".encode()
    return hmac.new(secret, message, hashlib.sha256).hexdigest()[:64]


def client_address(request: Request) -> str:
    """The caller's address. Only ``trusted_proxy_hops`` proxies may set X-Forwarded-For."""
    hops = settings.trusted_proxy_hops
    if hops > 0:
        forwarded = [
            part.strip()
            for part in request.headers.get("x-forwarded-for", "").split(",")
            if part.strip()
        ]
        if len(forwarded) >= hops:
            return forwarded[-hops]
    return request.client.host if request.client else "unknown"


class RateLimited(Exception):
    def __init__(self, scope: str, retry_after: int) -> None:
        super().__init__(f"Too many reports ({scope}); try again in {retry_after} s")
        self.scope, self.retry_after = scope, retry_after


class RateLimiterUnavailable(RuntimeError):
    pass


class RateLimiter(Protocol):
    async def hit(self, key: str, limit: int, window_seconds: int, amount: int = 1) -> int | None:
        """Count ``amount`` (one request by default). Returns None if allowed, else
        seconds until it would be."""
        ...


class MemoryRateLimiter:
    """Fixed windows in one process. For tests and local tools only."""

    def __init__(self, clock: Any = time.monotonic) -> None:
        self.clock = clock
        self._counts: dict[str, tuple[int, float]] = defaultdict(lambda: (0, 0.0))

    async def hit(self, key: str, limit: int, window_seconds: int, amount: int = 1) -> int | None:
        now = self.clock()
        bucket = math.floor(now / window_seconds)
        count, seen = self._counts[key]
        if seen != bucket:
            count = 0
        count += amount
        self._counts[key] = (count, bucket)
        if count > limit:
            return max(1, int(math.ceil((bucket + 1) * window_seconds - now)))
        return None


class RedisRateLimiter:
    """Fixed windows shared by every API process: INCR, and EXPIRE on the first hit."""

    def __init__(self, client: Any, prefix: str = "civix:rate") -> None:
        self.client, self.prefix = client, prefix

    @classmethod
    def from_url(cls, url: str) -> RedisRateLimiter:
        from app.infrastructure.redis_clients import request_client

        # Short timeouts: a Redis that stops answering counts as down, not a long wait.
        return cls(request_client(url))

    async def hit(self, key: str, limit: int, window_seconds: int, amount: int = 1) -> int | None:
        name = f"{self.prefix}:{key}"
        try:
            async with self.client.pipeline(transaction=True) as pipe:
                pipe.incrby(name, amount)
                pipe.expire(name, window_seconds, nx=True)
                pipe.ttl(name)
                count, _, ttl = await pipe.execute()
        except Exception as exc:  # redis is down or unreachable
            logger.warning("Report rate limiter unavailable: %s", exc)
            raise RateLimiterUnavailable(str(exc)) from exc
        if int(count) > limit:
            return max(1, int(ttl) if ttl and int(ttl) > 0 else window_seconds)
        return None


@lru_cache(maxsize=1)
def _default_limiter() -> RateLimiter:
    if settings.rate_limit_store == "memory":
        return MemoryRateLimiter()
    return RedisRateLimiter.from_url(settings.redis_url)


def get_report_limiter() -> RateLimiter:
    """FastAPI dependency: the report rate limiter for this process."""
    return _default_limiter()


async def check_report_limits(
    limiter: RateLimiter, *, account: str | None, source_key: str | None
) -> None:
    """Raise :class:`RateLimited` if this account or address has reported too often."""
    window = settings.report_rate_window_seconds
    checks: list[tuple[str, str, int]] = []
    if account is not None:
        checks.append(("account", f"report:acct:{account}", settings.reports_per_account))
    if source_key is not None:
        checks.append(("address", f"report:addr:{source_key}", settings.reports_per_address))
    for scope, key, limit in checks:
        retry = await limiter.hit(key, limit, window)
        if retry is not None:
            raise RateLimited(scope, retry)
