"""Open-Meteo weather provider implementation."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any, cast

import httpx

from app.infrastructure.config import settings
from app.providers.base import ProviderHealth, WeatherProvider

logger = logging.getLogger(__name__)

OPENMETEO_BASE_URL_DEFAULT = "https://api.open-meteo.com/v1"
OPENMETEO_TIMEOUT_DEFAULT = 10
OPENMETEO_RATE_LIMIT_RETRIES_DEFAULT = 3

_FIELD_MAPPING = {
    "temperature_2m": "temperature_c",
    "relative_humidity_2m": "humidity_percent",
    "precipitation": "precipitation_mm",
    "rain": "rain_mm",
    "wind_speed_10m": "wind_speed_ms",
    "wind_direction_10m": "wind_direction_deg",
    "visibility": "visibility_km",
    "precipitation_probability": "precipitation_probability_percent",
    "soil_moisture_0_1cm": "soil_moisture_percent",
}


class OpenMeteoWeatherProvider(WeatherProvider):
    """Concrete weather provider backed by the Open-Meteo API."""

    name = "open-meteo"

    def __init__(self) -> None:
        self._base_url = getattr(
            settings, "openmeteo_base_url", OPENMETEO_BASE_URL_DEFAULT
        )
        self._timeout = getattr(
            settings, "openmeteo_timeout_seconds", OPENMETEO_TIMEOUT_DEFAULT
        )
        self._rate_limit_retries = getattr(
            settings, "openmeteo_rate_limit_retries", OPENMETEO_RATE_LIMIT_RETRIES_DEFAULT
        )

    async def health(self) -> ProviderHealth:
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.get(f"{self._base_url}/forecast", params={
                    "latitude": 0.0,
                    "longitude": 0.0,
                    "current": "temperature_2m",
                    "timezone": "auto",
                })
                if response.status_code == 200:
                    return ProviderHealth(
                        ok=True, provider=self.name, detail="operational"
                    )
                return ProviderHealth(
                    ok=False,
                    provider=self.name,
                    detail=f"unexpected status {response.status_code}",
                )
        except Exception as exc:  # pragma: no cover - network dependent
            logger.warning("Open-Meteo health check failed: %s", exc)
            return ProviderHealth(ok=False, provider=self.name, detail=str(exc))

    async def get_current_conditions(self, lat: float, lon: float) -> dict[str, Any]:
        url = f"{self._base_url}/forecast"
        params = {
            "latitude": lat,
            "longitude": lon,
            "current": list(_FIELD_MAPPING.keys()),
            "timezone": "auto",
        }

        data = await self._request_with_retry(url, params)
        return self._normalize_current(data, lat, lon)

    async def get_forecast(self, lat: float, lon: float, hours: int) -> dict[str, Any]:
        url = f"{self._base_url}/forecast"
        forecast_hours = min(max(hours, 1), 168)
        params = {
            "latitude": lat,
            "longitude": lon,
            "hourly": list(_FIELD_MAPPING.keys()),
            "forecast_hours": forecast_hours,
            "timezone": "auto",
        }

        data = await self._request_with_retry(url, params)
        return self._normalize_forecast(data, lat, lon, hours)

    async def _request_with_retry(
        self, url: str, params: dict[str, Any]
    ) -> dict[str, Any]:
        last_exc: Exception | None = None
        for attempt in range(1, self._rate_limit_retries + 1):
            try:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    response = await client.get(url, params=params)
                    if response.status_code == 429:
                        if attempt < self._rate_limit_retries:
                            logger.warning(
                                "Open-Meteo rate limited (attempt %d/%d)",
                                attempt,
                                self._rate_limit_retries,
                            )
                            continue
                        response.raise_for_status()
                    response.raise_for_status()
                    return cast(dict[str, Any], response.json())
            except httpx.TimeoutException as exc:
                last_exc = exc
                logger.warning(
                    "Open-Meteo request timeout (attempt %d/%d)", attempt, self._rate_limit_retries
                )
            except httpx.HTTPStatusError as exc:
                last_exc = exc
                if exc.response.status_code >= 500 and attempt < self._rate_limit_retries:
                    logger.warning(
                        "Open-Meteo server error %d (attempt %d/%d)",
                        exc.response.status_code,
                        attempt,
                        self._rate_limit_retries,
                    )
                    continue
                raise
            except Exception as exc:
                last_exc = exc
                raise

        if last_exc is not None:
            raise last_exc
        return {}

    def _normalize_current(
        self, data: dict[str, Any], lat: float, lon: float
    ) -> dict[str, Any]:
        current = data.get("current", {})
        return {
            "provider": self.name,
            "observed_at": current.get("time"),
            "fetched_at": datetime.now(tz=UTC).isoformat(),
            "location": {"latitude": lat, "longitude": lon},
            "values": self._map_values(current),
            "units": self._map_units(data.get("current_units", {})),
            "is_forecast": False,
        }

    def _normalize_forecast(
        self, data: dict[str, Any], lat: float, lon: float, hours: int
    ) -> dict[str, Any]:
        hourly = data.get("hourly", {})
        times = hourly.get("time", [])
        series: list[dict[str, Any]] = []
        for i, t in enumerate(times):
            entry: dict[str, Any] = {
                "time": t,
                "values": {
                    k: (hourly[k][i] if i < len(hourly.get(k, [])) else None)
                    for k in hourly
                    if k != "time"
                },
            }
            series.append(entry)

        return {
            "provider": self.name,
            "fetched_at": datetime.now(tz=UTC).isoformat(),
            "location": {"latitude": lat, "longitude": lon},
            "forecast_horizon_hours": hours,
            "hourly": series,
            "units": self._map_units(data.get("hourly_units", {})),
            "is_forecast": True,
        }

    def _map_values(self, source: dict[str, Any]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for src_key, dst_key in _FIELD_MAPPING.items():
            if src_key in source:
                result[dst_key] = source[src_key]
        return result

    def _map_units(self, source: dict[str, Any]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for src_key, dst_key in _FIELD_MAPPING.items():
            if src_key in source:
                result[dst_key] = source[src_key]
        return result


__all__ = ["OpenMeteoWeatherProvider"]
