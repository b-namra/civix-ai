"""The rain-ingest job's fetch: one keyless request for the whole valley grid."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.rain.grid import cell_id_for, cells
from app.rain.ingest import RainFetchError, fetch
from app.roadevidence.rules import Params

NOW = datetime(2026, 7, 10, 6, 30, tzinfo=UTC)


def _answer(grid_size: int, per_hour: list[float | None]) -> list[dict]:  # type: ignore[type-arg]
    start = datetime(2026, 7, 9, 7, tzinfo=UTC)
    times = [(start + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in range(24)]
    return [
        {"latitude": 27.7, "longitude": 85.3, "hourly": {"time": times, "precipitation": per_hour}}
        for _ in range(grid_size)
    ]


def test_the_grid_covers_the_valley_and_every_point_has_one_cell() -> None:
    grid = cells()
    assert len(grid) == 24  # 0.14 x 0.10 degrees in 0.025-degree cells
    assert len({c.cell_id for c in grid}) == len(grid)
    for cell in grid:
        assert cell_id_for(cell.latitude, cell.longitude) == cell.cell_id
    assert cell_id_for(27.75, 85.40) is not None  # the far corner is inside
    assert cell_id_for(28.5, 85.3) is None


@pytest.mark.asyncio
async def test_hourly_rain_is_summed_over_the_short_and_long_windows() -> None:
    grid = cells()
    asked: list[httpx.Request] = []
    hourly: list[float | None] = [1.0] * 20 + [None, 2.0, 3.0, 4.0]  # last hour 06:00

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        return httpx.Response(200, json=_answer(len(grid), hourly))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        totals = await fetch(client, grid, NOW, Params())
    [request] = asked  # one request for every cell
    query = request.url.params
    assert query["hourly"] == "precipitation" and query["past_hours"] == "24"
    assert len(query["latitude"].split(",")) == len(grid)
    assert "apikey" not in str(request.url).lower()
    first = totals[0]
    assert first.mm_short == 9.0  # 04:00 missing, 2 + 3 + 4 in the last 3 hours
    assert first.mm_long == 29.0
    assert first.window_end == datetime(2026, 7, 10, 6, tzinfo=UTC)


@pytest.mark.asyncio
async def test_a_broken_or_odd_answer_is_an_error_not_zero_rain() -> None:
    grid = cells()
    cases = [
        httpx.Response(500, text="down"),
        httpx.Response(200, text="not json"),
        httpx.Response(200, json=_answer(len(grid) - 1, [0.0] * 24)),
        httpx.Response(200, json=_answer(len(grid), [None] * 24)),
        httpx.Response(200, json=[{"hourly": {}}] * len(grid)),
    ]
    for answer in cases:
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _, a=answer: a)) as c:
            with pytest.raises(RainFetchError):
                await fetch(c, grid, NOW, Params())

    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("slow", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(timeout)) as client:
        with pytest.raises(RainFetchError):
            await fetch(client, grid, NOW, Params())
    assert json.dumps(_answer(1, [0.0] * 24))  # the fixture itself is valid JSON


def test_the_job_is_on_the_celery_app_and_scheduled() -> None:
    from app.rain.worker import celery_app, ingest_rain

    assert "civix.ingest_rain" in celery_app.tasks
    assert ingest_rain.name == "civix.ingest_rain"
    schedule = celery_app.conf.beat_schedule
    assert schedule["ingest-rain"]["task"] == "civix.ingest_rain"
    assert schedule["ingest-rain"]["schedule"] == 15 * 60
    assert "process-outbox" in schedule  # the existing job is still there
