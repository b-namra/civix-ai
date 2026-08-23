"""Unit tests for snapshot ingestion and freshness semantics."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

from app.services.ingestion import (
    FRESH,
    STALE,
    UNAVAILABLE,
    FreshnessPolicy,
    SnapshotIngestionService,
)


def test_freshness_policy_configuration() -> None:
    policy = FreshnessPolicy(
        weather_observation_max_age_seconds=300,
        weather_forecast_max_age_seconds=1800,
        hydrology_max_age_seconds=600,
        hazard_max_age_seconds=120,
    )
    assert policy.weather_observation_max_age_seconds == 300
    assert policy.weather_forecast_max_age_seconds == 1800
    assert policy.hydrology_max_age_seconds == 600
    assert policy.hazard_max_age_seconds == 120


def test_freshness_policy_defaults() -> None:
    policy = FreshnessPolicy()
    assert policy.weather_observation_max_age_seconds == 600
    assert policy.weather_forecast_max_age_seconds == 3600
    assert policy.hydrology_max_age_seconds == 900
    assert policy.hazard_max_age_seconds == 300


async def test_snapshot_persists_with_freshness() -> None:
    mock_session = MagicMock()
    mock_session.add = MagicMock()
    mock_session.flush = AsyncMock()
    service = SnapshotIngestionService(session=mock_session)

    normalized = {
        "provider": "open-meteo",
        "fetched_at": datetime.now(tz=UTC).isoformat(),
        "values": {"temperature_c": 22.0},
        "units": {"temperature_c": "celsius"},
        "is_forecast": False,
    }

    snapshot = await service.persist_weather_snapshot(normalized)
    assert snapshot.provider == "open-meteo"
    assert mock_session.add.called
    assert mock_session.flush.called


async def test_stale_snapshot_not_returned_as_fresh() -> None:
    mock_session = MagicMock()
    mock_session.add = MagicMock()
    mock_session.flush = AsyncMock()
    service = SnapshotIngestionService(session=mock_session)

    old_fetched = datetime.now(tz=UTC) - __import__("datetime").timedelta(seconds=1200)

    normalized = {
        "provider": "open-meteo",
        "fetched_at": old_fetched.isoformat(),
        "values": {"temperature_c": 22.0},
        "units": {"temperature_c": "celsius"},
        "is_forecast": False,
    }

    snapshot = await service.persist_weather_snapshot(normalized)
    freshness = service.evaluate_freshness(snapshot.fetched_at, "weather_observation")
    assert freshness == STALE


async def test_evaluate_freshness_fresh() -> None:
    mock_session = AsyncMock()
    service = SnapshotIngestionService(session=mock_session)

    now = datetime.now(tz=UTC)
    assert service.evaluate_freshness(now, "weather_observation") == FRESH
    assert service.evaluate_freshness(now, "weather_forecast") == FRESH
    assert service.evaluate_freshness(now, "hydrology") == FRESH
    assert service.evaluate_freshness(now, "hazard") == FRESH


async def test_evaluate_freshness_unavailable() -> None:
    mock_session = AsyncMock()
    service = SnapshotIngestionService(session=mock_session)

    assert service.evaluate_freshness(None, "weather_observation") == UNAVAILABLE


async def test_hydrology_snapshot_persists() -> None:
    mock_session = MagicMock()
    mock_session.add = MagicMock()
    mock_session.flush = AsyncMock()
    service = SnapshotIngestionService(session=mock_session)

    normalized = {
        "provider": "dhm",
        "fetched_at": datetime.now(tz=UTC).isoformat(),
        "station_id": "station-1",
        "station_name": "Test Station",
        "value": 2.5,
        "unit": "m",
        "parameter": "water_level",
    }

    snapshot = await service.persist_hydrology_snapshot(normalized)
    assert snapshot.station_id == "station-1"
    assert snapshot.value == 2.5


async def test_hazard_observation_persists() -> None:
    mock_session = MagicMock()
    mock_session.add = MagicMock()
    mock_session.flush = AsyncMock()
    service = SnapshotIngestionService(session=mock_session)

    normalized = {
        "provider": "bipad",
        "fetched_at": datetime.now(tz=UTC).isoformat(),
        "hazard_type": "FLOOD",
        "severity": "HIGH",
        "description": "River overflow",
    }

    observation = await service.persist_hazard_observation(normalized)
    assert observation.hazard_type == "FLOOD"
    assert observation.severity == "HIGH"


__all__ = [
    "test_freshness_policy_configuration",
    "test_freshness_policy_defaults",
    "test_snapshot_persists_with_freshness",
    "test_stale_snapshot_not_returned_as_fresh",
    "test_evaluate_freshness_fresh",
    "test_evaluate_freshness_unavailable",
    "test_hydrology_snapshot_persists",
    "test_hazard_observation_persists",
]
