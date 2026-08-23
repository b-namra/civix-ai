"""Integration tests for the environment API surface.

Requires a live PostGIS database (DATABASE_URL configured). Data is seeded
through the ``db_session`` fixture and exercised via ``api_client``.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import Point

from app.domain.models import (
    HazardObservation,
    HydrologySnapshot,
    WeatherSnapshot,
)

pytestmark = pytest.mark.usefixtures("db_session")


def _point(lon: float = 85.324, lat: float = 27.717) -> object:
    return from_shape(Point(lon, lat), srid=4326)


async def test_weather_endpoint_returns_normalized_data(
    api_client: object,
    db_session: object,  # type: ignore[valid-type]
) -> None:
    client = api_client  # type: ignore[assignment]
    session = db_session  # type: ignore[assignment]

    snapshot = WeatherSnapshot(
        provider="open-meteo",
        observed_at=datetime.now(tz=UTC),
        fetched_at=datetime.now(tz=UTC),
        location=_point(),
        values={"temperature_c": 22.0, "humidity_percent": 65},
        units={"temperature_c": "celsius"},
        freshness={"state": "FRESH"},
    )
    session.add(snapshot)
    await session.commit()
    await session.refresh(snapshot)

    response = await client.get("/api/v1/environment/weather?lat=27.717&lon=85.324")  # type: ignore[attr-defined]
    assert response.status_code == 200
    body = response.json()
    assert body["provider"] == "open-meteo"
    assert body["values"]["temperature_c"] == 22.0
    assert body["freshness"]["state"] == "FRESH"


async def test_hydrology_endpoint_returns_normalized_data(
    api_client: object,
    db_session: object,  # type: ignore[valid-type]
) -> None:
    client = api_client  # type: ignore[assignment]
    session = db_session  # type: ignore[assignment]

    snapshot = HydrologySnapshot(
        provider="dhm",
        station_id="station-1",
        station_name="Test Station",
        observed_at=datetime.now(tz=UTC),
        fetched_at=datetime.now(tz=UTC),
        value=2.5,
        unit="m",
        parameter="water_level",
        freshness={"state": "FRESH"},
    )
    session.add(snapshot)
    await session.commit()
    await session.refresh(snapshot)

    response = await client.get("/api/v1/environment/hydrology?station_id=station-1")  # type: ignore[attr-defined]
    assert response.status_code == 200
    body = response.json()
    assert body["provider"] == "dhm"
    assert body["station_id"] == "station-1"
    assert body["value"] == 2.5
    assert body["freshness"]["state"] == "FRESH"


async def test_hazards_endpoint_returns_normalized_data(
    api_client: object,
    db_session: object,  # type: ignore[valid-type]
) -> None:
    client = api_client  # type: ignore[assignment]
    session = db_session  # type: ignore[assignment]

    hazard = HazardObservation(
        provider="bipad",
        hazard_type="FLOOD",
        severity="HIGH",
        description="River overflow near bridge",
        observed_at=datetime.now(tz=UTC),
        fetched_at=datetime.now(tz=UTC),
        freshness={"state": "FRESH"},
    )
    session.add(hazard)
    await session.commit()
    await session.refresh(hazard)

    response = await client.get("/api/v1/environment/hazards?lat=27.717&lon=85.324")  # type: ignore[attr-defined]
    assert response.status_code == 200
    body = response.json()
    assert isinstance(body, list)
    assert len(body) >= 1
    assert body[0]["provider"] == "bipad"
    assert body[0]["hazard_type"] == "FLOOD"
    assert body[0]["freshness"]["state"] == "FRESH"


async def test_environment_endpoint_metadata(
    api_client: object,
    db_session: object,  # type: ignore[valid-type]
) -> None:
    client = api_client  # type: ignore[assignment]
    session = db_session  # type: ignore[assignment]

    snapshot = WeatherSnapshot(
        provider="open-meteo",
        upstream_source="dhm",
        observed_at=datetime.now(tz=UTC),
        fetched_at=datetime.now(tz=UTC),
        location=_point(),
        values={"temperature_c": 22.0},
        units={"temperature_c": "celsius"},
        freshness={"state": "FRESH"},
    )
    session.add(snapshot)
    await session.commit()
    await session.refresh(snapshot)

    response = await client.get("/api/v1/environment/weather?lat=27.717&lon=85.324")  # type: ignore[attr-defined]
    assert response.status_code == 200
    body = response.json()
    assert "provider" in body
    assert "fetched_at" in body
    assert "freshness" in body
    assert body["upstream_source"] == "dhm"


async def test_weather_endpoint_404_when_no_data(
    api_client: object,
    db_session: object,  # type: ignore[valid-type]
) -> None:
    client = api_client  # type: ignore[assignment]

    response = await client.get("/api/v1/environment/weather?lat=0.0&lon=0.0")  # type: ignore[attr-defined]
    assert response.status_code == 404


async def test_hydrology_endpoint_404_when_no_data(
    api_client: object,
    db_session: object,  # type: ignore[valid-type]
) -> None:
    client = api_client  # type: ignore[assignment]

    response = await client.get("/api/v1/environment/hydrology?station_id=nonexistent")  # type: ignore[attr-defined]
    assert response.status_code == 404


__all__ = [
    "test_weather_endpoint_returns_normalized_data",
    "test_hydrology_endpoint_returns_normalized_data",
    "test_hazards_endpoint_returns_normalized_data",
    "test_environment_endpoint_metadata",
    "test_weather_endpoint_404_when_no_data",
    "test_hydrology_endpoint_404_when_no_data",
]
