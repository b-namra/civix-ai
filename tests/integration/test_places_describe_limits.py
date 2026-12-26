"""POST /places/describe: a cap on points per call, and a limit on points per account
or, when signed out, per network address."""

from __future__ import annotations

from typing import Any

import pytest

from app.api.main import app
from app.domain.enums import UserRole
from app.infrastructure.config import settings
from app.roadevidence.reporting import (
    MemoryRateLimiter,
    RateLimiterUnavailable,
    get_report_limiter,
)
from tests.integration.test_road_updates_api import World, world  # noqa: F401

pytestmark = pytest.mark.asyncio
URL = "/api/v1/places/describe"


def _points(n: int) -> dict[str, Any]:
    return {"points": [{"lat": 27.70 + i * 1e-4, "lon": 85.30} for i in range(n)]}


@pytest.fixture
def limiter(monkeypatch: pytest.MonkeyPatch) -> Any:
    memory = MemoryRateLimiter()
    app.dependency_overrides[get_report_limiter] = lambda: memory
    monkeypatch.setattr(settings, "places_describe_points_per_account", 150)
    monkeypatch.setattr(settings, "places_describe_points_per_address", 120)
    yield memory
    app.dependency_overrides.pop(get_report_limiter, None)


async def test_a_full_staff_page_fits_and_more_than_100_points_is_refused(
    world: World,  # noqa: F811
    limiter: Any,
) -> None:
    staff = await world.token(UserRole.MUNICIPAL_OPERATOR)
    full = await world.client.post(URL, json=_points(100), headers=staff)
    assert full.status_code == 200, full.text
    assert len(full.json()) == 100
    too_many = await world.client.post(URL, json=_points(101), headers=staff)
    assert too_many.status_code == 422


async def test_points_are_counted_per_account_and_per_address_when_signed_out(
    world: World,  # noqa: F811
    limiter: Any,
) -> None:
    staff = await world.token(UserRole.MUNICIPAL_OPERATOR)
    assert (await world.client.post(URL, json=_points(100), headers=staff)).status_code == 200
    over = await world.client.post(URL, json=_points(60), headers=staff)  # 160 > 150
    assert over.status_code == 429
    assert over.json()["detail"]["code"] == "RATE_LIMITED"
    assert int(over.headers["Retry-After"]) >= 1
    # another account, and a signed-out caller, have their own counts
    other = await world.token(UserRole.MUNICIPAL_OPERATOR)
    assert (await world.client.post(URL, json=_points(100), headers=other)).status_code == 200
    assert (await world.client.post(URL, json=_points(100))).status_code == 200
    assert (await world.client.post(URL, json=_points(30))).status_code == 429  # 130 > 120


async def test_when_the_counter_is_down_it_answers_503_like_the_other_limits(
    world: World,  # noqa: F811
) -> None:
    class Down:
        async def hit(self, *_: Any, **__: Any) -> int | None:
            raise RateLimiterUnavailable("redis is down")

    app.dependency_overrides[get_report_limiter] = lambda: Down()
    try:
        response = await world.client.post(URL, json=_points(1))
    finally:
        app.dependency_overrides.pop(get_report_limiter, None)
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "PLACES_UNAVAILABLE"
