"""Unit tests for the PostgisMapContextProvider (Phase 1)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.providers.base import ProviderHealth
from app.providers.postgis_map import PostgisMapContextProvider


def _make_session() -> AsyncMock:
    session = AsyncMock(spec=AsyncSession)
    return session


def test_provider_name() -> None:
    session = _make_session()
    provider = PostgisMapContextProvider(session)
    assert provider.name == "postgis-map"


async def test_get_road_context_returns_nearest() -> None:
    session = _make_session()
    mock_result = MagicMock()
    mock_result.first.return_value = ("primary", 42.5)
    session.execute.return_value = mock_result

    provider = PostgisMapContextProvider(session)
    result = await provider.get_road_context(27.70, 85.325)

    assert result["road_class"] == "primary"
    assert result["distance_m"] == pytest.approx(42.5)
    assert session.execute.called


async def test_get_road_context_no_roads() -> None:
    session = _make_session()
    mock_result = MagicMock()
    mock_result.first.return_value = None
    session.execute.return_value = mock_result

    provider = PostgisMapContextProvider(session)
    result = await provider.get_road_context(27.70, 85.325)

    assert result == {}


async def test_get_nearby_critical_facilities_returns_list() -> None:
    session = _make_session()
    mock_result = MagicMock()
    mock_result.first.return_value = None
    mock_result.fetchall.return_value = [
        ("Bir Hospital", "hospital", 150.0),
        ("Tribhuvan University", "school", 300.0),
    ]
    session.execute.return_value = mock_result

    provider = PostgisMapContextProvider(session)
    result = await provider.get_nearby_critical_facilities(27.70, 85.325, 500.0)

    assert len(result) == 2
    assert result[0]["name"] == "Bir Hospital"
    assert result[0]["facility_type"] == "hospital"
    assert result[0]["distance_m"] == pytest.approx(150.0)
    assert result[1]["name"] == "Tribhuvan University"
    assert result[1]["facility_type"] == "school"


async def test_get_nearby_critical_facilities_empty() -> None:
    session = _make_session()
    mock_result = MagicMock()
    mock_result.first.return_value = None
    mock_result.fetchall.return_value = []
    session.execute.return_value = mock_result

    provider = PostgisMapContextProvider(session)
    result = await provider.get_nearby_critical_facilities(27.70, 85.325, 100.0)

    assert result == []


async def test_get_nearby_critical_facilities_zero_radius() -> None:
    session = _make_session()
    mock_result = MagicMock()
    mock_result.first.return_value = None
    mock_result.fetchall.return_value = []
    session.execute.return_value = mock_result

    provider = PostgisMapContextProvider(session)
    result = await provider.get_nearby_critical_facilities(27.70, 85.325, 0.0)

    assert result == []
    passed_args = session.execute.call_args[0][0]
    assert "0" in str(passed_args) or ":radius" in str(passed_args)


async def test_health_ok() -> None:
    session = _make_session()
    session.execute.return_value = MagicMock()

    provider = PostgisMapContextProvider(session)
    health = await provider.health()

    assert isinstance(health, ProviderHealth)
    assert health.ok is True
    assert health.provider == "postgis-map"


async def test_health_degraded() -> None:
    session = _make_session()
    session.execute.side_effect = Exception("db down")

    provider = PostgisMapContextProvider(session)
    health = await provider.health()

    assert health.ok is False
    assert "db down" in health.detail


__all__ = [
    "test_provider_name",
    "test_get_road_context_returns_nearest",
    "test_get_road_context_no_roads",
    "test_get_nearby_critical_facilities_returns_list",
    "test_get_nearby_critical_facilities_empty",
    "test_get_nearby_critical_facilities_zero_radius",
    "test_health_ok",
    "test_health_degraded",
]
