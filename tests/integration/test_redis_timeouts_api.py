# ruff: noqa: F811  (the `world` fixture is imported from the road-update tests)
"""Sending a road report while Redis accepts connections but never answers: the API
answers 503, as it does when Redis is down, within about a second."""

from __future__ import annotations

import asyncio
import time

import pytest

from app.api.main import app
from app.roadevidence.reporting import RedisRateLimiter, get_report_limiter
from tests.integration.test_photo_ai_job import NEAR_BC
from tests.integration.test_road_updates_api import World, world  # noqa: F401
from tests.unit.test_redis_timeouts import QUICK, silent_redis  # noqa: F401

pytestmark = pytest.mark.asyncio


async def test_a_road_report_gets_503_quickly_when_redis_stops_answering(
    world: World,
    silent_redis: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.infrastructure.config import settings

    monkeypatch.setattr(settings, "trusted_proxy_hops", 1)
    limiter = RedisRateLimiter.from_url(silent_redis)
    app.dependency_overrides[get_report_limiter] = lambda: limiter
    try:
        start = time.monotonic()
        response = await asyncio.wait_for(
            world.client.post(
                "/api/v1/routing/evidence",
                json={**NEAR_BC, "condition": "IMPASSABLE"},
                headers={"X-Forwarded-For": "203.0.113.10"},
            ),
            timeout=QUICK * 2,
        )
        elapsed = time.monotonic() - start
    finally:
        app.dependency_overrides.pop(get_report_limiter, None)
    assert response.status_code == 503, response.text
    assert response.json()["detail"]["code"] == "REPORTS_UNAVAILABLE"
    assert elapsed < QUICK
