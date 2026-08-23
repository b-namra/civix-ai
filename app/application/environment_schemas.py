"""Application-layer schemas for environment data responses."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class WeatherResponse(BaseModel):
    """Normalized weather response with metadata."""

    model_config = ConfigDict(from_attributes=True)

    provider: str
    upstream_source: str | None = None
    observed_at: datetime | None = None
    fetched_at: datetime | None = None
    freshness: dict[str, Any] | None = None
    values: dict[str, Any] | None = None
    units: dict[str, Any] | None = None
    forecast_horizon_hours: int | None = None
    hourly: list[dict[str, Any]] | None = None
    is_forecast: bool = False


class HydrologyResponse(BaseModel):
    """Normalized hydrology response with metadata."""

    model_config = ConfigDict(from_attributes=True)

    provider: str
    upstream_source: str | None = None
    observed_at: datetime | None = None
    fetched_at: datetime | None = None
    freshness: dict[str, Any] | None = None
    station_id: str | None = None
    station_name: str | None = None
    value: float | None = None
    unit: str | None = None
    parameter: str | None = None
    confidence: float | None = None


class HazardResponse(BaseModel):
    """Normalized hazard response with metadata."""

    model_config = ConfigDict(from_attributes=True)

    provider: str
    upstream_source: str | None = None
    observed_at: datetime | None = None
    fetched_at: datetime | None = None
    freshness: dict[str, Any] | None = None
    hazard_type: str | None = None
    severity: str | None = None
    description: str | None = None
    confidence: float | None = None


__all__ = [
    "WeatherResponse",
    "HydrologyResponse",
    "HazardResponse",
]
