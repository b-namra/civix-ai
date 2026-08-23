"""Application-layer repositories for environment snapshot data."""

from __future__ import annotations

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.models import HazardObservation, HydrologySnapshot, WeatherSnapshot


async def get_latest_weather_snapshot(
    session: AsyncSession,
) -> WeatherSnapshot | None:
    """Return the most recent weather snapshot, or None."""
    stmt = (
        select(WeatherSnapshot)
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
    stmt = (
        select(HazardObservation)
        .order_by(desc(HazardObservation.fetched_at))
        .limit(limit)
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


__all__ = [
    "get_latest_weather_snapshot",
    "get_latest_hydrology_snapshot",
    "get_latest_hazard_observations",
]
