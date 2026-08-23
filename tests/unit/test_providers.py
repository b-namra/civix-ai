"""Unit tests for the provider abstraction (abstract base classes)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
import respx

from app.providers.base import (
    BaseProvider,
    GeoPoint,
    HazardProvider,
    HydrologyProvider,
    MapContextProvider,
    ProviderHealth,
    TrafficProvider,
    WeatherProvider,
)
from app.providers.openmeteo import OpenMeteoWeatherProvider


def test_base_provider_cannot_be_instantiated() -> None:
    with pytest.raises(TypeError):
        BaseProvider()  # type: ignore[abstract]


def test_weather_provider_cannot_be_instantiated() -> None:
    with pytest.raises(TypeError):
        WeatherProvider()  # type: ignore[abstract]


def test_hydrology_provider_cannot_be_instantiated() -> None:
    with pytest.raises(TypeError):
        HydrologyProvider()  # type: ignore[abstract]


def test_hazard_provider_cannot_be_instantiated() -> None:
    with pytest.raises(TypeError):
        HazardProvider()  # type: ignore[abstract]


def test_map_context_provider_cannot_be_instantiated() -> None:
    with pytest.raises(TypeError):
        MapContextProvider()  # type: ignore[abstract]


def test_traffic_provider_cannot_be_instantiated() -> None:
    with pytest.raises(TypeError):
        TrafficProvider()  # type: ignore[abstract]


class DummyWeatherProvider(WeatherProvider):
    name = "dummy-weather"

    async def health(self) -> ProviderHealth:
        return ProviderHealth(ok=True, provider=self.name)

    async def get_current_conditions(self, lat: float, lon: float) -> dict[str, Any]:
        return {"temperature_c": 21.0, "lat": lat, "lon": lon}

    async def get_forecast(self, lat: float, lon: float, hours: int) -> dict[str, Any]:
        return {"hours": hours, "lat": lat, "lon": lon}


class DummyHydrologyProvider(HydrologyProvider):
    name = "dummy-hydrology"

    async def health(self) -> ProviderHealth:
        return ProviderHealth(ok=True, provider=self.name)

    async def get_station(self, station_id: str) -> dict[str, Any]:
        return {"station_id": station_id}

    async def get_latest_level(self, station_id: str) -> dict[str, Any]:
        return {"station_id": station_id, "level_m": 1.2}

    async def get_recent_levels(self, station_id: str) -> list[dict[str, Any]]:
        return [{"station_id": station_id, "level_m": 1.2}]


class DummyHazardProvider(HazardProvider):
    name = "dummy-hazard"

    async def health(self) -> ProviderHealth:
        return ProviderHealth(ok=True, provider=self.name)

    async def get_active_hazards(self, area: GeoPoint) -> list[dict[str, Any]]:
        return [{"type": "flood", "lat": area.latitude, "lon": area.longitude}]


class DummyMapContextProvider(MapContextProvider):
    name = "dummy-map"

    async def health(self) -> ProviderHealth:
        return ProviderHealth(ok=True, provider=self.name)

    async def get_road_context(self, lat: float, lon: float) -> dict[str, Any]:
        return {"road": "main-st", "lat": lat, "lon": lon}

    async def get_nearby_critical_facilities(
        self, lat: float, lon: float, radius_m: float
    ) -> list[dict[str, Any]]:
        return [{"name": "hospital", "distance_m": radius_m / 2}]


class DummyTrafficProvider(TrafficProvider):
    name = "dummy-traffic"

    async def health(self) -> ProviderHealth:
        return ProviderHealth(ok=True, provider=self.name)

    async def get_traffic_state(self, lat: float, lon: float) -> dict[str, Any]:
        return {"congestion": "low", "lat": lat, "lon": lon}


async def test_concrete_weather_provider_implements_contract() -> None:
    provider = DummyWeatherProvider()
    health = await provider.health()
    assert isinstance(health, ProviderHealth)
    assert health.ok is True
    assert await provider.get_current_conditions(27.7, 85.3) == {
        "temperature_c": 21.0,
        "lat": 27.7,
        "lon": 85.3,
    }
    assert await provider.get_forecast(27.7, 85.3, 12) == {
        "hours": 12,
        "lat": 27.7,
        "lon": 85.3,
    }


async def test_concrete_hydrology_provider_implements_contract() -> None:
    provider = DummyHydrologyProvider()
    assert await provider.get_station("s1") == {"station_id": "s1"}
    assert await provider.get_latest_level("s1") == {
        "station_id": "s1",
        "level_m": 1.2,
    }
    assert await provider.get_recent_levels("s1") == [
        {"station_id": "s1", "level_m": 1.2}
    ]
    assert (await provider.health()).ok is True


async def test_concrete_hazard_provider_implements_contract() -> None:
    provider = DummyHazardProvider()
    hazards = await provider.get_active_hazards(
        GeoPoint(latitude=27.7, longitude=85.3)
    )
    assert hazards == [{"type": "flood", "lat": 27.7, "lon": 85.3}]


async def test_concrete_map_context_provider_implements_contract() -> None:
    provider = DummyMapContextProvider()
    assert await provider.get_road_context(27.7, 85.3) == {
        "road": "main-st",
        "lat": 27.7,
        "lon": 85.3,
    }
    facilities = await provider.get_nearby_critical_facilities(
        27.7, 85.3, 100.0
    )
    assert facilities == [{"name": "hospital", "distance_m": 50.0}]


async def test_concrete_traffic_provider_implements_contract() -> None:
    provider = DummyTrafficProvider()
    assert await provider.get_traffic_state(27.7, 85.3) == {
        "congestion": "low",
        "lat": 27.7,
        "lon": 85.3,
    }


def test_geo_point_roundtrip() -> None:
    point = GeoPoint(latitude=27.7, longitude=85.3)
    shapely_point = point.to_point()
    assert shapely_point.x == 85.3
    assert shapely_point.y == 27.7


def test_provider_health_unhealthy() -> None:
    health = ProviderHealth(ok=False, provider="x", detail="boom")
    assert health.ok is False
    assert health.detail == "boom"


# ---------------------------------------------------------------------------
# Open-Meteo provider tests (Phase 0B)
# ---------------------------------------------------------------------------


@respx.mock
async def test_openmeteo_normalization() -> None:
    respx.get("https://api.open-meteo.com/v1/forecast").mock(
        return_value=httpx.Response(
            200,
            json={
                "current": {
                    "time": "2024-01-15T12:00:00Z",
                    "temperature_2m": 22.5,
                    "relative_humidity_2m": 65,
                    "precipitation": 0.1,
                    "rain": 0.0,
                    "wind_speed_10m": 3.2,
                    "wind_direction_10m": 180,
                    "visibility": 10.0,
                    "precipitation_probability": 20,
                    "soil_moisture_0_1cm": 0.35,
                },
                "current_units": {
                    "temperature_2m": "celsius",
                    "relative_humidity_2m": "%",
                    "precipitation": "mm",
                    "rain": "mm",
                    "wind_speed_10m": "km/h",
                    "wind_direction_10m": "deg",
                    "visibility": "km",
                    "precipitation_probability": "%",
                    "soil_moisture_0_1cm": "m3/m3",
                },
            },
        )
    )

    provider = OpenMeteoWeatherProvider()
    result = await provider.get_current_conditions(27.7, 85.3)

    assert result["provider"] == "open-meteo"
    assert result["is_forecast"] is False
    assert result["values"]["temperature_c"] == 22.5
    assert result["values"]["humidity_percent"] == 65
    assert result["values"]["precipitation_mm"] == 0.1
    assert result["values"]["rain_mm"] == 0.0
    assert result["values"]["wind_speed_ms"] == 3.2
    assert result["values"]["wind_direction_deg"] == 180
    assert result["values"]["visibility_km"] == 10.0
    assert result["values"]["precipitation_probability_percent"] == 20
    assert result["values"]["soil_moisture_percent"] == 0.35
    assert result["location"]["latitude"] == 27.7
    assert result["location"]["longitude"] == 85.3


@respx.mock
async def test_openmeteo_missing_fields() -> None:
    respx.get("https://api.open-meteo.com/v1/forecast").mock(
        return_value=httpx.Response(
            200,
            json={
                "current": {
                    "time": "2024-01-15T12:00:00Z",
                    "temperature_2m": 18.0,
                },
                "current_units": {
                    "temperature_2m": "celsius",
                },
            },
        )
    )

    provider = OpenMeteoWeatherProvider()
    result = await provider.get_current_conditions(27.7, 85.3)

    assert result["values"]["temperature_c"] == 18.0
    assert "humidity_percent" not in result["values"]
    assert "wind_speed_ms" not in result["values"]


@respx.mock
async def test_openmeteo_timeout() -> None:
    respx.get("https://api.open-meteo.com/v1/forecast").mock(
        side_effect=httpx.TimeoutException("timeout")
    )

    provider = OpenMeteoWeatherProvider()
    with pytest.raises(httpx.TimeoutException):
        await provider.get_current_conditions(27.7, 85.3)


@respx.mock
async def test_openmeteo_429() -> None:
    route = respx.get("https://api.open-meteo.com/v1/forecast")
    route.mock(
        side_effect=[
            httpx.Response(429, text="Too Many Requests"),
            httpx.Response(
                200,
                json={
                    "current": {
                        "time": "2024-01-15T12:00:00Z",
                        "temperature_2m": 20.0,
                    },
                    "current_units": {"temperature_2m": "celsius"},
                },
            ),
        ]
    )

    provider = OpenMeteoWeatherProvider()
    result = await provider.get_current_conditions(27.7, 85.3)
    assert result["values"]["temperature_c"] == 20.0


@respx.mock
async def test_openmeteo_5xx() -> None:
    respx.get("https://api.open-meteo.com/v1/forecast").mock(
        return_value=httpx.Response(502, text="Bad Gateway")
    )

    provider = OpenMeteoWeatherProvider()
    with pytest.raises(httpx.HTTPStatusError):
        await provider.get_current_conditions(27.7, 85.3)


@respx.mock
async def test_openmeteo_malformed() -> None:
    respx.get("https://api.open-meteo.com/v1/forecast").mock(
        return_value=httpx.Response(200, text="not json")
    )

    provider = OpenMeteoWeatherProvider()
    with pytest.raises(ValueError):
        await provider.get_current_conditions(27.7, 85.3)


__all__ = [
    "test_base_provider_cannot_be_instantiated",
    "test_weather_provider_cannot_be_instantiated",
    "test_hydrology_provider_cannot_be_instantiated",
    "test_hazard_provider_cannot_be_instantiated",
    "test_map_context_provider_cannot_be_instantiated",
    "test_traffic_provider_cannot_be_instantiated",
    "test_concrete_weather_provider_implements_contract",
    "test_concrete_hydrology_provider_implements_contract",
    "test_concrete_hazard_provider_implements_contract",
    "test_concrete_map_context_provider_implements_contract",
    "test_concrete_traffic_provider_implements_contract",
    "test_geo_point_roundtrip",
    "test_provider_health_unhealthy",
    "test_openmeteo_normalization",
    "test_openmeteo_missing_fields",
    "test_openmeteo_timeout",
    "test_openmeteo_429",
    "test_openmeteo_5xx",
    "test_openmeteo_malformed",
]
