"""Environment data routes.

Route handlers read normalized Civix data from the persistence layer and
include metadata (provider, observed_at, fetched_at, freshness/status).
External APIs are NOT called per request.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.environment_repositories import (
    get_latest_hazard_observations,
    get_latest_hydrology_snapshot,
    get_latest_weather_snapshot,
)
from app.application.environment_schemas import (
    HazardResponse,
    HydrologyResponse,
    WeatherResponse,
)
from app.infrastructure.database import get_db

logger = logging.getLogger(__name__)

router = APIRouter(tags=["environment"])


@router.get("/environment/weather", response_model=WeatherResponse)
async def get_weather(
    lat: float = Query(..., description="Latitude of the query point"),
    lon: float = Query(..., description="Longitude of the query point"),
    session: AsyncSession = Depends(get_db),
) -> WeatherResponse:
    """Return the latest normalized weather data with metadata."""
    snapshot = await get_latest_weather_snapshot(session, latitude=lat, longitude=lon)
    if snapshot is None:
        raise HTTPException(
            status_code=404,
            detail="No weather data available. Data is refreshed by the ingestion scheduler.",
        )

    return WeatherResponse(
        provider=snapshot.provider,
        upstream_source=snapshot.upstream_source,
        observed_at=snapshot.observed_at,
        fetched_at=snapshot.fetched_at,
        freshness=snapshot.freshness,
        values=snapshot.values,
        units=snapshot.units,
        forecast_horizon_hours=snapshot.forecast_horizon_hours,
        is_forecast=snapshot.forecast_horizon_hours is not None
        and snapshot.forecast_horizon_hours > 0,
    )


@router.get("/environment/hydrology", response_model=HydrologyResponse)
async def get_hydrology(
    station_id: str = Query(..., description="Hydrology station identifier"),
    session: AsyncSession = Depends(get_db),
) -> HydrologyResponse:
    """Return the latest normalized hydrology data for a station."""
    snapshot = await get_latest_hydrology_snapshot(session, station_id)
    if snapshot is None:
        raise HTTPException(
            status_code=404,
            detail=f"No hydrology data available for station '{station_id}'.",
        )

    return HydrologyResponse(
        provider=snapshot.provider,
        upstream_source=snapshot.upstream_source,
        observed_at=snapshot.observed_at,
        fetched_at=snapshot.fetched_at,
        freshness=snapshot.freshness,
        station_id=snapshot.station_id,
        station_name=snapshot.station_name,
        value=snapshot.value,
        unit=snapshot.unit,
        parameter=snapshot.parameter,
        confidence=snapshot.confidence,
    )


@router.get("/environment/hazards", response_model=list[HazardResponse])
async def get_hazards(
    lat: float = Query(..., description="Latitude of the query point"),
    lon: float = Query(..., description="Longitude of the query point"),
    session: AsyncSession = Depends(get_db),
) -> list[HazardResponse]:
    """Return the latest normalized hazard observations."""
    observations = await get_latest_hazard_observations(session)
    return [
        HazardResponse(
            provider=obs.provider,
            upstream_source=obs.upstream_source,
            observed_at=obs.observed_at,
            fetched_at=obs.fetched_at,
            freshness=obs.freshness,
            hazard_type=obs.hazard_type,
            severity=obs.severity,
            description=obs.description,
            confidence=obs.confidence,
        )
        for obs in observations
    ]


__all__ = ["router"]
