# ruff: noqa: F811  (the `world` fixture is imported from the road-update tests)
"""The sign-in and sign-up limit is counted in Redis, so it holds across API processes,
and signing in is refused (not unlimited) when Redis is down."""

from __future__ import annotations

import itertools
import os
import uuid

import pytest

from app.api.main import app
from app.api.routes import official_auth
from app.infrastructure.config import settings
from app.roadevidence.reporting import RedisRateLimiter
from tests.integration.test_road_updates_api import World, world  # noqa: F401

pytestmark = pytest.mark.asyncio
LOGIN = "/api/v1/auth/login"


def _redis(url: str) -> RedisRateLimiter:
    import redis.asyncio as redis

    return RedisRateLimiter(redis.from_url(url), prefix=f"civix:test:{uuid.uuid4().hex}")


async def test_two_api_processes_share_one_counter(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = os.environ.get("REDIS_TEST_URL")
    if not url:
        pytest.skip("REDIS_TEST_URL is not set")
    monkeypatch.setattr(settings, "signin_attempts_per_address", 3)
    first = _redis(url)
    second = RedisRateLimiter(_redis(url).client, prefix=first.prefix)  # another process
    turns = itertools.cycle([first, second])
    app.dependency_overrides[official_auth.get_signin_limiter] = lambda: next(turns)

    body = {"username": "nobody-here", "password": "wrong password, long enough"}
    answers = [(await world.client.post(LOGIN, json=body)).status_code for _ in range(4)]
    assert answers == [401, 401, 401, 429]
    blocked = await world.client.post(LOGIN, json=body)
    assert blocked.status_code == 429 and int(blocked.headers["Retry-After"]) > 0
    # Sign-up shares the same counter.
    signup = await world.client.post(
        "/api/v1/auth/register",
        json={"username": "new-person", "password": "a long enough password"},
    )
    assert signup.status_code == 429


async def test_sign_in_fails_closed_when_redis_is_down(world: World) -> None:
    down = _redis("redis://127.0.0.1:1/0")  # nothing listens there
    app.dependency_overrides[official_auth.get_signin_limiter] = lambda: down
    response = await world.client.post(
        LOGIN, json={"username": "someone", "password": "a long enough password"}
    )
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "SIGN_IN_UNAVAILABLE"
