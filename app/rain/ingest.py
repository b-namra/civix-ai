"""Fetch recent rainfall for every valley grid cell and store the accumulated totals.

Source: Open-Meteo's forecast API (``settings.rain_source_url``), which needs no
key, is free for non-commercial use (under 10,000 calls a day), and licenses its
data CC BY 4.0, so the attribution below must be shown wherever rain is used.
One request asks for the last 24 hours of hourly precipitation for every cell
centre at once.

If the fetch fails or its answer can't be read, the old totals are kept but the
status row says ``ok = false``, and live routing then applies no risk effect.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.config import settings
from app.rain.grid import Cell, cells
from app.roadevidence.models import RainCellTotal, RainFeedStatus
from app.roadevidence.rules import DEFAULT_PARAMS, Params

logger = logging.getLogger(__name__)

SOURCE = "open-meteo"
ATTRIBUTION = "Weather data by Open-Meteo.com (CC BY 4.0)"


class RainFetchError(RuntimeError):
    pass


@dataclass(frozen=True)
class CellTotals:
    cell: Cell
    mm_short: float
    mm_long: float
    window_end: datetime


def _hours(window: timedelta) -> int:
    return max(1, round(window.total_seconds() / 3600))


async def fetch(
    client: httpx.AsyncClient, grid: Sequence[Cell], now: datetime, params: Params
) -> list[CellTotals]:
    """Ask Open-Meteo for the last ``rain_long_window`` of hourly precipitation per cell."""
    long_hours = _hours(params.rain_long_window)
    short_hours = _hours(params.rain_short_window)
    try:
        response = await client.get(
            settings.rain_source_url,
            params={
                "latitude": ",".join(f"{c.latitude:.4f}" for c in grid),
                "longitude": ",".join(f"{c.longitude:.4f}" for c in grid),
                "hourly": "precipitation",
                "past_hours": long_hours,
                "forecast_hours": 0,
                "timezone": "GMT",
            },
            timeout=settings.rain_request_timeout_seconds,
        )
        response.raise_for_status()
        body = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise RainFetchError(f"Rain source request failed: {exc}") from exc
    places = body if isinstance(body, list) else [body]
    if len(places) != len(grid):
        raise RainFetchError(f"Rain source answered {len(places)} places for {len(grid)} cells")
    totals = []
    for cell, place in zip(grid, places, strict=True):
        totals.append(_totals(cell, place, now, short_hours, long_hours))
    return totals


def _totals(
    cell: Cell, place: dict[str, Any], now: datetime, short_hours: int, long_hours: int
) -> CellTotals:
    try:
        times = place["hourly"]["time"]
        values = place["hourly"]["precipitation"]
    except (KeyError, TypeError) as exc:
        raise RainFetchError("Rain source answer has no hourly precipitation") from exc
    hours: list[tuple[datetime, float]] = []
    for text, value in zip(times, values, strict=False):
        when = datetime.fromisoformat(text).replace(tzinfo=UTC)  # GMT, as asked
        if when <= now and value is not None:
            hours.append((when, max(0.0, float(value))))
    if not hours:
        raise RainFetchError(f"No rain readings for cell {cell.cell_id}")
    hours.sort()
    end = hours[-1][0]
    # Each hourly value is the rain in the hour before its time stamp.
    short = sum(v for t, v in hours if t > end - timedelta(hours=short_hours))
    long = sum(v for t, v in hours if t > end - timedelta(hours=long_hours))
    return CellTotals(cell, round(short, 2), round(long, 2), end)


async def store(db: AsyncSession, totals: Sequence[CellTotals], now: datetime) -> None:
    for item in totals:
        values = {
            "cell_id": item.cell.cell_id,
            "latitude": item.cell.latitude,
            "longitude": item.cell.longitude,
            "mm_short": item.mm_short,
            "mm_long": item.mm_long,
            "window_end": item.window_end,
            "fetched_at": now,
            "source": SOURCE,
        }
        await db.execute(
            insert(RainCellTotal)
            .values(**values)
            .on_conflict_do_update(index_elements=["cell_id"], set_=values)
        )


async def set_status(db: AsyncSession, *, ok: bool, now: datetime, error: str | None) -> None:
    values: dict[str, Any] = {
        "id": 1,
        "ok": ok,
        "checked_at": now,
        "error": error,
        "source": SOURCE,
    }
    update = dict(values)
    if ok:
        values["last_success_at"] = update["last_success_at"] = now
    await db.execute(
        insert(RainFeedStatus)
        .values(**values)
        .on_conflict_do_update(index_elements=["id"], set_=update)
    )


async def ingest(
    session_factory: Callable[[], Any],
    client: httpx.AsyncClient,
    *,
    now: datetime | None = None,
    params: Params = DEFAULT_PARAMS,
) -> bool:
    """Fetch and store. Returns whether it worked; a failure only sets the flag."""
    now = now or datetime.now(UTC)
    grid = cells()
    try:
        totals = await fetch(client, grid, now, params)
    except RainFetchError as exc:
        logger.warning("Rain ingest failed: %s", exc)
        async with session_factory() as db:
            await set_status(db, ok=False, now=now, error=str(exc)[:1000])
            await db.commit()
        return False
    async with session_factory() as db:
        await store(db, totals, now)
        await set_status(db, ok=True, now=now, error=None)
        await db.commit()
    logger.info("Rain ingest stored %d cells", len(totals))
    return True
