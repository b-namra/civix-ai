"""Rain forecast for the next 24 hours, checked against the reporting-rate thresholds.

Source: Open-Meteo's forecast API (``settings.rain_forecast_url``), one request for
every cell centre of the valley rain grid (``app/rain/grid.py``). A cell is listed
when its forecast rain in any 3 consecutive hours, or over the whole 24 hours,
reaches the thresholds in ``rules.Params`` (``rain_report_rate_short_mm`` and
``rain_report_rate_long_mm``). Those thresholds are a reporting-rate heuristic:
citizens' flood reports rise past them. So a listed cell is labelled
"forecast rain above reporting threshold". It is not a flood prediction.

The answer is kept for ``settings.rain_forecast_cache_minutes``. When the feed fails,
the overview says the forecast is unavailable and lists nothing: an old forecast is
never shown as a current one.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from app.infrastructure.config import settings
from app.rain.grid import Cell, cells
from app.roadevidence.rules import DEFAULT_PARAMS, Params

logger = logging.getLogger(__name__)

SOURCE = "open-meteo-forecast"
ATTRIBUTION = "Weather data by Open-Meteo.com (CC BY 4.0)"
LABEL = "forecast rain above reporting threshold"
NOTE = (
    "Forecast rain at or above the amounts past which citizens' flood reports rise "
    "(a reporting-rate heuristic). It is not a flood prediction."
)
UNAVAILABLE = "The rain forecast feed is unavailable right now, so no rain warnings are shown."
HORIZON_HOURS = 24
#: After a failure, wait this long before asking the feed again.
RETRY_AFTER = timedelta(minutes=2)


class ForecastError(RuntimeError):
    pass


@dataclass(frozen=True)
class CellForecast:
    cell: Cell
    peak_short_mm: float
    peak_short_start: datetime | None
    total_mm: float


def _hours(window: timedelta) -> int:
    return max(1, round(window.total_seconds() / 3600))


async def fetch(
    client: httpx.AsyncClient, grid: Sequence[Cell], now: datetime, params: Params
) -> list[CellForecast]:
    """Ask for the next ``HORIZON_HOURS`` of hourly precipitation for every cell."""
    try:
        response = await client.get(
            settings.rain_forecast_url,
            params={
                "latitude": ",".join(f"{c.latitude:.4f}" for c in grid),
                "longitude": ",".join(f"{c.longitude:.4f}" for c in grid),
                "hourly": "precipitation",
                "past_hours": 0,
                "forecast_hours": HORIZON_HOURS,
                "timezone": "GMT",
            },
            timeout=settings.rain_forecast_timeout_seconds,
        )
        response.raise_for_status()
        body = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise ForecastError(f"Forecast request failed: {exc}") from exc
    places = body if isinstance(body, list) else [body]
    if len(places) != len(grid):
        raise ForecastError(f"Forecast answered {len(places)} places for {len(grid)} cells")
    return [_cell(c, p, now, params) for c, p in zip(grid, places, strict=True)]


def _cell(cell: Cell, place: Any, now: datetime, params: Params) -> CellForecast:
    try:
        times = place["hourly"]["time"]
        values = place["hourly"]["precipitation"]
    except (KeyError, TypeError) as exc:
        raise ForecastError("Forecast answer has no hourly precipitation") from exc
    end = now + timedelta(hours=HORIZON_HOURS)
    hours: list[tuple[datetime, float]] = []
    for text, value in zip(times, values, strict=False):
        try:
            when = datetime.fromisoformat(text).replace(tzinfo=UTC)  # GMT, as asked
        except (TypeError, ValueError) as exc:
            raise ForecastError("Forecast answer has an unreadable time") from exc
        # Each hourly value is the rain in the hour before its time stamp.
        if now < when <= end and value is not None:
            hours.append((when, max(0.0, float(value))))
    if not hours:
        raise ForecastError(f"No forecast hours for cell {cell.cell_id}")
    hours.sort()
    span = _hours(params.rain_short_window)
    peak, peak_start = 0.0, None
    for i in range(len(hours)):
        window = [v for t, v in hours[i:] if t <= hours[i][0] + timedelta(hours=span - 1)]
        if sum(window) > peak:
            peak, peak_start = sum(window), hours[i][0] - timedelta(hours=1)
    return CellForecast(cell, round(peak, 1), peak_start, round(sum(v for _, v in hours), 1))


def warnings(forecasts: Sequence[CellForecast], params: Params) -> list[dict[str, Any]]:
    """Cells whose forecast reaches either reporting-rate threshold, wettest first."""
    found: list[tuple[float, dict[str, Any]]] = []
    short_h, long_h = _hours(params.rain_short_window), _hours(params.rain_long_window)
    for item in forecasts:
        short = item.peak_short_mm >= params.rain_report_rate_short_mm
        long = item.total_mm >= params.rain_report_rate_long_mm
        if not (short or long):
            continue
        found.append(
            (
                max(item.peak_short_mm, item.total_mm),
                {
                    "kind": "RAIN_FORECAST",
                    "label": LABEL,
                    "cell_id": item.cell.cell_id,
                    "center": {"lat": item.cell.latitude, "lon": item.cell.longitude},
                    f"peak_{short_h}h_mm": item.peak_short_mm,
                    f"peak_{short_h}h_starts_at": item.peak_short_start,
                    f"total_next_{long_h}h_mm": item.total_mm,
                    "above": [
                        *(
                            [f"{params.rain_report_rate_short_mm:g} mm in {short_h} h"]
                            if short
                            else []
                        ),
                        *(
                            [f"{params.rain_report_rate_long_mm:g} mm in {long_h} h"]
                            if long
                            else []
                        ),
                    ],
                },
            )
        )
    found.sort(key=lambda pair: -pair[0])
    return [warning for _, warning in found]


ClientFactory = Callable[[], httpx.AsyncClient]


@dataclass
class ForecastCache:
    """One forecast per ``rain_forecast_cache_minutes``, shared by every request."""

    client_factory: ClientFactory = field(default=lambda: httpx.AsyncClient())
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))
    _value: dict[str, Any] | None = None
    _until: float = 0.0
    _last_success_at: datetime | None = None
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def get(self, params: Params = DEFAULT_PARAMS) -> dict[str, Any]:
        if self._value is not None and time.monotonic() < self._until:
            return self._value
        async with self._lock:
            if self._value is not None and time.monotonic() < self._until:
                return self._value
            self._value, ttl = await self._fetch(params)
            self._until = time.monotonic() + ttl.total_seconds()
            return self._value

    async def _fetch(self, params: Params) -> tuple[dict[str, Any], timedelta]:
        now = self.clock()
        base = {
            "source": SOURCE,
            "attribution": ATTRIBUTION,
            "label": LABEL,
            "note": NOTE,
            "horizon_hours": HORIZON_HOURS,
            "thresholds": {
                f"mm_in_{_hours(params.rain_short_window)}h": params.rain_report_rate_short_mm,
                f"mm_in_{_hours(params.rain_long_window)}h": params.rain_report_rate_long_mm,
            },
            "checked_at": now,
        }
        try:
            async with self.client_factory() as client:
                forecasts = await fetch(client, cells(), now, params)
        except ForecastError as exc:
            logger.warning("Rain forecast unavailable: %s", exc)
            value = {
                **base,
                "available": False,
                "message": UNAVAILABLE,
                "last_success_at": self._last_success_at,
                "warnings": [],
            }
            return value, RETRY_AFTER
        self._last_success_at = now
        value = {
            **base,
            "available": True,
            "message": None,
            "last_success_at": now,
            "cells_checked": len(forecasts),
            "warnings": warnings(forecasts, params),
        }
        return value, timedelta(minutes=settings.rain_forecast_cache_minutes)


_cache: ForecastCache | None = None


def get_forecast_cache() -> ForecastCache:
    global _cache
    if _cache is None:
        _cache = ForecastCache()
    return _cache


def reset_forecast_cache(cache: ForecastCache | None = None) -> None:
    """Forget the cached forecast (tests), or install ``cache``."""
    global _cache
    _cache = cache
