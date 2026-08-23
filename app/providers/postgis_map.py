"""PostGIS-backed map context provider (Phase 1)."""

from __future__ import annotations

import logging
from typing import Any

from geoalchemy2.shape import from_shape
from shapely.geometry import Point
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.providers.base import MapContextProvider, ProviderHealth

logger = logging.getLogger(__name__)


class PostgisMapContextProvider(MapContextProvider):
    """Map context provider backed by local PostGIS data.

    All spatial queries run entirely in the database using PostGIS functions
    (``ST_DWithin``, ``ST_Distance``, ``<->``) so that no large geometry sets
    are transferred into Python.
    """

    name = "postgis-map"

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_road_context(self, lat: float, lon: float) -> dict[str, Any]:
        """Return the nearest road segment class and distance in metres."""
        point = from_shape(Point(lon, lat), srid=4326)
        stmt = text(
            """
            SELECT
                road_class,
                ST_Distance(geometry, :point::geography) AS distance_m
            FROM road_segments
            ORDER BY geometry <-> :point
            LIMIT 1
            """
        )
        result = await self._session.execute(stmt, {"point": point})
        row = result.first()
        if row is None:
            return {}
        road_class, distance_m = row
        return {
            "road_class": road_class,
            "distance_m": float(distance_m) if distance_m is not None else None,
        }

    async def get_nearby_critical_facilities(
        self, lat: float, lon: float, radius_m: float
    ) -> list[dict[str, Any]]:
        """Return critical facilities within ``radius_m`` metres of ``(lat, lon)``."""
        point = from_shape(Point(lon, lat), srid=4326)
        stmt = text(
            """
            SELECT
                name,
                facility_type,
                ST_Distance(geometry, :point::geography) AS distance_m
            FROM critical_facilities
            WHERE ST_DWithin(geometry, :point::geography, :radius)
            ORDER BY ST_Distance(geometry, :point::geography)
            """
        )
        result = await self._session.execute(
            stmt, {"point": point, "radius": radius_m}
        )
        return [
            {
                "name": row[0],
                "facility_type": row[1],
                "distance_m": float(row[2]) if row[2] is not None else None,
            }
            for row in result.fetchall()
        ]

    async def health(self) -> ProviderHealth:
        try:
            await self._session.execute(text("SELECT 1"))
            return ProviderHealth(ok=True, provider=self.name)
        except Exception as exc:
            logger.warning("PostgisMapContextProvider health check failed: %s", exc)
            return ProviderHealth(ok=False, provider=self.name, detail=str(exc))


__all__ = ["PostgisMapContextProvider"]
