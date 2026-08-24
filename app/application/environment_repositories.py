"""Application-layer repositories for environment snapshot data."""

from __future__ import annotations

from geoalchemy2 import Geography
from sqlalchemy import cast, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.models import HazardObservation, HydrologySnapshot, WeatherSnapshot


async def get_latest_weather_snapshot(
    session: AsyncSession,
    *,
    latitude: float,
    longitude: float,
    max_distance_m: int = 50_000,
) -> WeatherSnapshot | None:
    """Return the newest snapshot close enough to represent the query point."""
    target = func.ST_SetSRID(func.ST_MakePoint(longitude, latitude), 4326)
    stmt = (
        select(WeatherSnapshot)
        .where(
            WeatherSnapshot.location.is_not(None),
            func.ST_DWithin(
                cast(WeatherSnapshot.location, Geography),
                cast(target, Geography),
                max_distance_m,
            ),
        )
        .order_by(desc(WeatherSnapshot.fetched_at))
        .limit(1)
    )
    result = await session.execute(stmt)
    return result.scalars().first()


async def get_latest_hydrology_snapshot(
    session: AsyncSession, station_id: str
) -> HydrologySnapshot | None:
    """Return the most recent hydrology snapshot for a station, or None."""
    stmt = (
        select(HydrologySnapshot)
        .where(HydrologySnapshot.station_id == station_id)
        .order_by(desc(HydrologySnapshot.fetched_at))
        .limit(1)
    )
    result = await session.execute(stmt)
    return result.scalars().first()


async def get_latest_hazard_observations(
    session: AsyncSession, limit: int = 50
) -> list[HazardObservation]:
    """Return the most recent hazard observations."""
    stmt = select(HazardObservation).order_by(desc(HazardObservation.fetched_at)).limit(limit)
    result = await session.execute(stmt)
    return list(result.scalars().all())


__all__ = [
    "get_latest_weather_snapshot",
    "get_latest_hydrology_snapshot",
    "get_latest_hazard_observations",
]
