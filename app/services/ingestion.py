"""Persistence and cache semantics for external data snapshots."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.models import (
    HazardObservation,
    HydrologySnapshot,
    WeatherSnapshot,
)

logger = logging.getLogger(__name__)

FRESH = "FRESH"
STALE = "STALE"
UNAVAILABLE = "UNAVAILABLE"


@dataclass(frozen=True)
class FreshnessPolicy:
    """Explicit freshness thresholds for external data snapshots."""

    weather_observation_max_age_seconds: int = 600
    weather_forecast_max_age_seconds: int = 3600
    hydrology_max_age_seconds: int = 900
    hazard_max_age_seconds: int = 300


class SnapshotIngestionService:
    """Persist normalized snapshots and evaluate their freshness."""

    def __init__(self, session: AsyncSession, policy: FreshnessPolicy | None = None) -> None:
        self._session = session
        self._policy = policy or FreshnessPolicy()

    def evaluate_freshness(
        self,
        fetched_at: datetime | None,
        snapshot_type: str,
    ) -> str:
        if fetched_at is None:
            return UNAVAILABLE
        age = datetime.now(tz=UTC) - fetched_at
        max_age = self._get_max_age(snapshot_type)
        if age.total_seconds() <= max_age:
            return FRESH
        return STALE

    def _get_max_age(self, snapshot_type: str) -> int:
        if snapshot_type == "weather_observation":
            return self._policy.weather_observation_max_age_seconds
        if snapshot_type == "weather_forecast":
            return self._policy.weather_forecast_max_age_seconds
        if snapshot_type == "hydrology":
            return self._policy.hydrology_max_age_seconds
        if snapshot_type == "hazard":
            return self._policy.hazard_max_age_seconds
        return 300

    async def persist_weather_snapshot(
        self,
        normalized: dict[str, Any],
        location: Any | None = None,
    ) -> WeatherSnapshot:
        fetched_at = self._parse_datetime(normalized.get("fetched_at"))
        observed_at = self._parse_datetime(normalized.get("observed_at"))
        generated_at = fetched_at
        is_forecast = normalized.get("is_forecast", False)
        snapshot_type = "weather_forecast" if is_forecast else "weather_observation"
        freshness_state = self.evaluate_freshness(fetched_at, snapshot_type)

        snapshot = WeatherSnapshot(
            provider=normalized.get("provider", "unknown"),
            upstream_source=normalized.get("upstream_source"),
            observed_at=observed_at,
            generated_at=generated_at,
            fetched_at=fetched_at,
            location=location,
            forecast_horizon_hours=normalized.get("forecast_horizon_hours"),
            values=normalized.get("values"),
            units=normalized.get("units"),
            confidence=normalized.get("confidence"),
            raw_payload=normalized.get("raw_payload"),
            freshness={"state": freshness_state, "evaluated_at": datetime.now(tz=UTC).isoformat()},
        )
        self._session.add(snapshot)
        await self._session.flush()
        logger.debug(
            "Persisted weather snapshot provider=%s freshness=%s",
            snapshot.provider,
            freshness_state,
        )
        return snapshot

    async def persist_hydrology_snapshot(
        self,
        normalized: dict[str, Any],
        location: Any | None = None,
    ) -> HydrologySnapshot:
        fetched_at = self._parse_datetime(normalized.get("fetched_at"))
        observed_at = self._parse_datetime(normalized.get("observed_at"))
        freshness_state = self.evaluate_freshness(fetched_at, "hydrology")

        snapshot = HydrologySnapshot(
            provider=normalized.get("provider", "unknown"),
            upstream_source=normalized.get("upstream_source"),
            observed_at=observed_at,
            fetched_at=fetched_at,
            station_id=normalized.get("station_id"),
            station_name=normalized.get("station_name"),
            location=location,
            value=normalized.get("value"),
            unit=normalized.get("unit"),
            parameter=normalized.get("parameter"),
            confidence=normalized.get("confidence"),
            raw_payload=normalized.get("raw_payload"),
            freshness={"state": freshness_state, "evaluated_at": datetime.now(tz=UTC).isoformat()},
        )
        self._session.add(snapshot)
        await self._session.flush()
        logger.debug(
            "Persisted hydrology snapshot provider=%s freshness=%s",
            snapshot.provider,
            freshness_state,
        )
        return snapshot

    async def persist_hazard_observation(
        self,
        normalized: dict[str, Any],
        location: Any | None = None,
    ) -> HazardObservation:
        fetched_at = self._parse_datetime(normalized.get("fetched_at"))
        observed_at = self._parse_datetime(normalized.get("observed_at"))
        freshness_state = self.evaluate_freshness(fetched_at, "hazard")

        observation = HazardObservation(
            provider=normalized.get("provider", "unknown"),
            upstream_source=normalized.get("upstream_source"),
            observed_at=observed_at,
            fetched_at=fetched_at,
            hazard_type=normalized.get("hazard_type"),
            severity=normalized.get("severity"),
            location=location,
            description=normalized.get("description"),
            raw_payload=normalized.get("raw_payload"),
            confidence=normalized.get("confidence"),
            freshness={"state": freshness_state, "evaluated_at": datetime.now(tz=UTC).isoformat()},
        )
        self._session.add(observation)
        await self._session.flush()
        logger.debug(
            "Persisted hazard observation provider=%s freshness=%s",
            observation.provider,
            freshness_state,
        )
        return observation

    async def get_latest_weather_snapshot(
        self,
    ) -> WeatherSnapshot | None:
        stmt = (
            select(WeatherSnapshot)
            .order_by(desc(WeatherSnapshot.fetched_at))
            .limit(1)
        )
        result = await self._session.execute(stmt)
        return result.scalars().first()

    async def get_latest_hydrology_snapshot(
        self, station_id: str
    ) -> HydrologySnapshot | None:
        stmt = (
            select(HydrologySnapshot)
            .where(HydrologySnapshot.station_id == station_id)
            .order_by(desc(HydrologySnapshot.fetched_at))
            .limit(1)
        )
        result = await self._session.execute(stmt)
        return result.scalars().first()

    async def get_latest_hazard_observations(
        self, limit: int = 50
    ) -> list[HazardObservation]:
        stmt = (
            select(HazardObservation)
            .order_by(desc(HazardObservation.fetched_at))
            .limit(limit)
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    def _parse_datetime(self, value: Any) -> datetime | None:
        if value is None:
            return None
        if isinstance(value, datetime):
            return value
        if isinstance(value, str):
            try:
                return datetime.fromisoformat(value)
            except ValueError:
                return None
        return None


__all__ = [
    "FRESH",
    "STALE",
    "UNAVAILABLE",
    "FreshnessPolicy",
    "SnapshotIngestionService",
]
