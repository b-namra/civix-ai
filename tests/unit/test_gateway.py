"""Unit tests for the Civix Data Gateway."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock

from app.providers.base import GeoPoint
from app.services.gateway import DataGateway, ProviderHealthService
from app.services.ingestion import SnapshotIngestionService


def _make_weather_snapshot(**kwargs: Any) -> Any:
    snapshot = MagicMock()
    for key, value in kwargs.items():
        setattr(snapshot, key, value)
    return snapshot


async def test_gateway_calls_provider_async() -> None:
    mock_provider = AsyncMock()
    mock_provider.name = "test-weather"
    mock_provider.get_current_conditions.return_value = {
        "provider": "test-weather",
        "values": {"temperature_c": 25.0},
        "fetched_at": datetime.now(tz=UTC).isoformat(),
    }

    mock_ingestion = MagicMock(spec=SnapshotIngestionService)
    mock_ingestion.get_latest_weather_snapshot.return_value = None

    gateway = DataGateway(
        weather_provider=mock_provider, ingestion=mock_ingestion
    )
    result = await gateway.get_current_weather(GeoPoint(27.7, 85.3))

    mock_provider.get_current_conditions.assert_called_once_with(27.7, 85.3)
    assert result is not None
    assert result["values"]["temperature_c"] == 25.0


async def test_gateway_provider_failure() -> None:
    mock_provider = AsyncMock()
    mock_provider.name = "test-weather"
    mock_provider.get_current_conditions.side_effect = RuntimeError("provider down")

    mock_ingestion = MagicMock(spec=SnapshotIngestionService)
    mock_ingestion.get_latest_weather_snapshot.return_value = None

    gateway = DataGateway(
        weather_provider=mock_provider, ingestion=mock_ingestion
    )
    result = await gateway.get_current_weather(GeoPoint(27.7, 85.3))

    assert result is None
    assert gateway._health.get_status("test-weather") == "unavailable"


async def test_gateway_returns_normalized_data() -> None:
    mock_provider = AsyncMock()
    mock_provider.name = "test-hazard"
    mock_provider.get_active_hazards.return_value = [
        {
            "provider": "test-hazard",
            "hazard_type": "FLOOD",
            "severity": "HIGH",
            "location": {"latitude": 27.7, "longitude": 85.3},
        }
    ]

    mock_ingestion = MagicMock(spec=SnapshotIngestionService)
    mock_ingestion.get_latest_hazard_observations.return_value = []

    gateway = DataGateway(
        hazard_provider=mock_provider, ingestion=mock_ingestion
    )
    result = await gateway.get_active_hazards(GeoPoint(27.7, 85.3))

    assert len(result) == 1
    assert result[0]["hazard_type"] == "FLOOD"
    assert result[0]["provider"] == "test-hazard"


async def test_gateway_returns_stale_data_on_provider_failure() -> None:
    mock_provider = AsyncMock()
    mock_provider.name = "test-weather"
    mock_provider.get_current_conditions.side_effect = RuntimeError("provider down")

    stale_snapshot = _make_weather_snapshot(
        provider="test-weather",
        values={"temperature_c": 20.0},
        fetched_at=datetime.now(tz=UTC),
        freshness={"state": "STALE"},
    )
    mock_ingestion = MagicMock(spec=SnapshotIngestionService)
    mock_ingestion.get_latest_weather_snapshot.return_value = stale_snapshot

    gateway = DataGateway(
        weather_provider=mock_provider, ingestion=mock_ingestion
    )
    result = await gateway.get_current_weather(GeoPoint(27.7, 85.3))

    assert result is not None
    assert result["values"]["temperature_c"] == 20.0


async def test_provider_health_service_tracks_state() -> None:
    health_service = ProviderHealthService()
    assert health_service.get_status("unknown") == "unknown"

    health_service.record_success("p1", datetime.now(tz=UTC))
    assert health_service.get_status("p1") == "healthy"

    health_service.record_failure("p1", "connection reset")
    assert health_service.get_status("p1") == "degraded"

    record = health_service.get_record("p1")
    assert record["failure_reason"] == "connection reset"
    assert record["last_success_at"] is not None


__all__ = [
    "test_gateway_calls_provider_async",
    "test_gateway_provider_failure",
    "test_gateway_returns_normalized_data",
    "test_gateway_returns_stale_data_on_provider_failure",
    "test_provider_health_service_tracks_state",
]
