"""Civix Data Gateway and provider health tracking."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from app.domain.models import (
    HazardObservation,
    HydrologySnapshot,
    WeatherSnapshot,
)
from app.providers.base import (
    GeoPoint,
    HazardProvider,
    WeatherProvider,
)
from app.services.ingestion import (
    FRESH,
    SnapshotIngestionService,
)

logger = logging.getLogger(__name__)


class ProviderHealthService:
    """Track provider health state internally (not exposed publicly)."""

    def __init__(self) -> None:
        self._records: dict[str, dict[str, Any]] = {}

    def record_success(self, provider: str, timestamp: datetime | None = None) -> None:
        ts = timestamp or datetime.now(tz=UTC)
        record = self._records.setdefault(provider, {})
        record["last_success_at"] = ts
        record["last_failure_at"] = record.get("last_failure_at")
        record["failure_reason"] = None
        record["status"] = "healthy"

    def record_failure(self, provider: str, reason: str) -> None:
        ts = datetime.now(tz=UTC)
        record = self._records.setdefault(provider, {})
        record["last_failure_at"] = ts
        record["failure_reason"] = reason
        record["status"] = "degraded" if record.get("last_success_at") else "unavailable"

    def get_record(self, provider: str) -> dict[str, Any]:
        return self._records.get(provider, {})

    def get_status(self, provider: str) -> str:
        record = self._records.get(provider, {})
        status = record.get("status")
        return str(status) if status is not None else "unknown"


class DataGateway:
    """Orchestrates external data retrieval with persistence-first semantics.

    Provider implementation details remain behind interfaces. External APIs are
    NOT called per frontend request; data is refreshed by scheduled jobs and
    read from the persistence layer by API handlers.
    """

    def __init__(
        self,
        weather_provider: WeatherProvider | None = None,
        hazard_provider: HazardProvider | None = None,
        ingestion: SnapshotIngestionService | None = None,
        health_service: ProviderHealthService | None = None,
    ) -> None:
        self._weather_provider = weather_provider
        self._hazard_provider = hazard_provider
        self._ingestion = ingestion
        self._health = health_service or ProviderHealthService()

    async def get_current_weather(self, location: GeoPoint) -> dict[str, Any] | None:
        if self._ingestion is not None:
            snapshot = await self._ingestion.get_latest_weather_snapshot()
            if snapshot is not None:
                freshness = self._ingestion.evaluate_freshness(
                    snapshot.fetched_at, "weather_observation"
                )
                if freshness == FRESH:
                    return self._snapshot_to_dict(snapshot)

        if self._weather_provider is None:
            return None

        try:
            data = await self._weather_provider.get_current_conditions(
                location.latitude, location.longitude
            )
            if self._ingestion is not None:
                from geoalchemy2.shape import from_shape
                from shapely.geometry import Point

                geom = from_shape(Point(location.longitude, location.latitude), srid=4326)
                data["location_geom"] = geom
                await self._ingestion.persist_weather_snapshot(data, location=geom)
            self._health.record_success(self._weather_provider.name)
            return data
        except Exception as exc:
            logger.warning("Weather provider failed: %s", exc)
            self._health.record_failure(self._weather_provider.name, str(exc))
            if self._ingestion is not None:
                snapshot = await self._ingestion.get_latest_weather_snapshot()
                if snapshot is not None:
                    return self._snapshot_to_dict(snapshot)
            return None

    async def get_weather_forecast(
        self, location: GeoPoint, horizon_hours: int
    ) -> dict[str, Any] | None:
        if self._weather_provider is None:
            return None

        try:
            data = await self._weather_provider.get_forecast(
                location.latitude, location.longitude, horizon_hours
            )
            if self._ingestion is not None:
                from geoalchemy2.shape import from_shape
                from shapely.geometry import Point

                geom = from_shape(Point(location.longitude, location.latitude), srid=4326)
                data["location_geom"] = geom
                await self._ingestion.persist_weather_snapshot(data, location=geom)
            self._health.record_success(self._weather_provider.name)
            return data
        except Exception as exc:
            logger.warning("Weather forecast provider failed: %s", exc)
            self._health.record_failure(self._weather_provider.name, str(exc))
            return None

    async def get_latest_hydrology(self, station_id: str) -> dict[str, Any] | None:
        if self._ingestion is not None:
            snapshot = await self._ingestion.get_latest_hydrology_snapshot(station_id)
            if snapshot is not None:
                freshness = self._ingestion.evaluate_freshness(
                    snapshot.fetched_at, "hydrology"
                )
                if freshness == FRESH:
                    return self._hydrology_snapshot_to_dict(snapshot)

        return None

    async def get_active_hazards(self, area: GeoPoint) -> list[dict[str, Any]]:
        if self._hazard_provider is None:
            return []

        try:
            hazards = await self._hazard_provider.get_active_hazards(area)
            if self._ingestion is not None:
                from geoalchemy2.shape import from_shape
                from shapely.geometry import Point

                geom = from_shape(Point(area.longitude, area.latitude), srid=4326)
                for hazard in hazards:
                    hazard["location_geom"] = geom
                    await self._ingestion.persist_hazard_observation(hazard, location=geom)
            self._health.record_success(self._hazard_provider.name)
            return hazards
        except Exception as exc:
            logger.warning("Hazard provider failed: %s", exc)
            self._health.record_failure(self._hazard_provider.name, str(exc))
            if self._ingestion is not None:
                observations = await self._ingestion.get_latest_hazard_observations()
                return [self._hazard_observation_to_dict(obs) for obs in observations]
            return []

    def _snapshot_to_dict(self, snapshot: WeatherSnapshot) -> dict[str, Any]:
        return {
            "provider": snapshot.provider,
            "upstream_source": snapshot.upstream_source,
            "observed_at": snapshot.observed_at.isoformat() if snapshot.observed_at else None,
            "fetched_at": snapshot.fetched_at.isoformat() if snapshot.fetched_at else None,
            "freshness": snapshot.freshness,
            "values": snapshot.values,
            "units": snapshot.units,
            "forecast_horizon_hours": snapshot.forecast_horizon_hours,
        }

    def _hydrology_snapshot_to_dict(
        self, snapshot: HydrologySnapshot
    ) -> dict[str, Any]:
        return {
            "provider": snapshot.provider,
            "upstream_source": snapshot.upstream_source,
            "observed_at": snapshot.observed_at.isoformat() if snapshot.observed_at else None,
            "fetched_at": snapshot.fetched_at.isoformat() if snapshot.fetched_at else None,
            "freshness": snapshot.freshness,
            "station_id": snapshot.station_id,
            "station_name": snapshot.station_name,
            "value": snapshot.value,
            "unit": snapshot.unit,
            "parameter": snapshot.parameter,
            "confidence": snapshot.confidence,
        }

    def _hazard_observation_to_dict(
        self, observation: HazardObservation
    ) -> dict[str, Any]:
        return {
            "provider": observation.provider,
            "upstream_source": observation.upstream_source,
            "observed_at": observation.observed_at.isoformat() if observation.observed_at else None,
            "fetched_at": observation.fetched_at.isoformat() if observation.fetched_at else None,
            "freshness": observation.freshness,
            "hazard_type": observation.hazard_type,
            "severity": observation.severity,
            "description": observation.description,
            "confidence": observation.confidence,
        }


__all__ = ["DataGateway", "ProviderHealthService"]
