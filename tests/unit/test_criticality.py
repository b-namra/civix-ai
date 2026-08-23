"""Unit tests for criticality feature extraction (Phase 1)."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.criticality import extract_context_features


def _make_mock_session() -> AsyncMock:
    session = AsyncMock(spec=AsyncSession)

    def _side_effect(stmt: Any, params: Any = None) -> MagicMock:
        sql = str(stmt)
        mock_result = MagicMock()
        if "road_segments" in sql and "ORDER BY" in sql:
            mock_result.first.return_value = ("primary", 42.0)
        elif "critical_facilities" in sql and "facility_type = 'hospital'" in sql:
            mock_result.first.return_value = (250.0,)
        elif "critical_facilities" in sql and "facility_type = 'school'" in sql:
            mock_result.first.return_value = (120.0,)
        elif "critical_facilities" in sql and "ST_DWithin" in sql and "UNION ALL" not in sql:
            mock_result.first.return_value = (3,)
        elif "UNION ALL" in sql and "points_of_interest" in sql:
            mock_result.first.return_value = (7,)
        elif "administrative_boundaries" in sql and "ST_Contains" in sql:
            mock_result.first.return_value = ("ward-12",)
        elif "incidents" in sql:
            mock_result.first.return_value = (2,)
        else:
            mock_result.first.return_value = None
        mock_result.fetchall.return_value = []
        return mock_result

    session.execute.side_effect = _side_effect
    return session


async def test_extract_road_class() -> None:
    session = _make_mock_session()
    features = await extract_context_features(session, 27.70, 85.325)
    assert features.road_class == "primary"


async def test_extract_no_road_class() -> None:
    session = AsyncMock(spec=AsyncSession)
    session.execute.side_effect = lambda *a, **kw: (_ for _ in ()).throw(Exception("no data"))
    features = await extract_context_features(session, 27.70, 85.325)
    assert features.road_class is None


async def test_extract_hospital_distance() -> None:
    session = _make_mock_session()
    features = await extract_context_features(session, 27.70, 85.325)
    assert features.hospital_distance_m == pytest.approx(250.0)


async def test_extract_school_distance() -> None:
    session = _make_mock_session()
    features = await extract_context_features(session, 27.70, 85.325)
    assert features.school_distance_m == pytest.approx(120.0)


async def test_extract_critical_facility_count() -> None:
    session = _make_mock_session()
    features = await extract_context_features(session, 27.70, 85.325)
    assert features.critical_facility_count_500m == 3


async def test_extract_facility_count_includes_pois() -> None:
    session = _make_mock_session()
    features = await extract_context_features(session, 27.70, 85.325)
    assert features.facility_count_500m == 7


async def test_extract_ward_lookup() -> None:
    session = _make_mock_session()
    features = await extract_context_features(session, 27.70, 85.325)
    assert features.ward_id == "ward-12"


async def test_extract_no_ward() -> None:
    session = AsyncMock(spec=AsyncSession)
    session.execute.side_effect = lambda *a, **kw: (_ for _ in ()).throw(Exception("no data"))
    features = await extract_context_features(session, 27.70, 85.325)
    assert features.ward_id is None


async def test_extract_historical_incident_count() -> None:
    session = _make_mock_session()
    features = await extract_context_features(session, 27.70, 85.325)
    assert features.historical_incident_count_100m_12m == 2


async def test_extract_historical_incident_count_zero() -> None:
    session = AsyncMock(spec=AsyncSession)

    def _side_effect(stmt: Any, params: Any = None) -> MagicMock:
        sql = str(stmt)
        mock_result = MagicMock()
        if "incidents" in sql:
            mock_result.first.return_value = (0,)
        else:
            mock_result.first.return_value = None
        mock_result.fetchall.return_value = []
        return mock_result

    session.execute.side_effect = _side_effect
    features = await extract_context_features(session, 27.70, 85.325)
    assert features.historical_incident_count_100m_12m == 0


async def test_extract_defaults_when_no_data() -> None:
    session = AsyncMock(spec=AsyncSession)
    session.execute.side_effect = lambda *a, **kw: (_ for _ in ()).throw(Exception("no data"))
    features = await extract_context_features(session, 27.70, 85.325)
    assert features.road_class is None
    assert features.hospital_distance_m is None
    assert features.school_distance_m is None
    assert features.critical_facility_count_500m == 0
    assert features.facility_count_500m == 0
    assert features.historical_incident_count_100m_12m == 0
    assert features.ward_id is None


__all__ = [
    "test_extract_road_class",
    "test_extract_no_road_class",
    "test_extract_hospital_distance",
    "test_extract_school_distance",
    "test_extract_critical_facility_count",
    "test_extract_facility_count_includes_pois",
    "test_extract_ward_lookup",
    "test_extract_no_ward",
    "test_extract_historical_incident_count",
    "test_extract_historical_incident_count_zero",
    "test_extract_defaults_when_no_data",
]
