"""Which municipality and ward a reported point belongs to.

* ``IN_WARD``: inside a loaded ward of the municipality that covers the point.
* ``WARD_UNKNOWN``: inside a municipality but no loaded ward covers it (for example
  Kathmandu wards 24 and 25, whose OSM outlines don't close). The municipality takes
  the report, and its municipal office handles it.
* ``OUTSIDE_SERVICE_AREA``: boundaries are loaded, and the point is outside the
  service area box or outside every municipality.
* ``NO_BOUNDARIES``: no municipality has a boundary yet, so nothing can be placed and
  the caller keeps its old rule (the account's municipality).
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.core_models import Municipality, Ward
from app.infrastructure.config import get_settings

log = logging.getLogger(__name__)

IN_WARD = "IN_WARD"
WARD_UNKNOWN = "WARD_UNKNOWN"
OUTSIDE_SERVICE_AREA = "OUTSIDE_SERVICE_AREA"
NO_BOUNDARIES = "NO_BOUNDARIES"


@dataclass(frozen=True)
class Placement:
    status: str
    municipality_id: uuid.UUID | None = None
    municipality_code: str | None = None
    ward_id: uuid.UUID | None = None
    ward_code: str | None = None


def in_service_box(lon: float, lat: float, box: tuple[float, float, float, float]) -> bool:
    west, south, east, north = box
    return west <= lon <= east and south <= lat <= north


async def place(
    db: AsyncSession,
    lon: float,
    lat: float,
    *,
    box: tuple[float, float, float, float] | None = None,
) -> Placement:
    """Place a point; logs "ward unknown" when a municipality but no ward covers it."""
    loaded = await db.scalar(
        select(Municipality.id).where(Municipality.boundary.is_not(None)).limit(1)
    )
    if loaded is None:
        return Placement(NO_BOUNDARIES)
    box = box or get_settings().service_area_bbox
    if not in_service_box(lon, lat, box):
        return Placement(OUTSIDE_SERVICE_AREA)
    point = func.ST_SetSRID(func.ST_MakePoint(lon, lat), 4326)
    municipality = (
        await db.execute(
            select(Municipality)
            .where(func.ST_Covers(Municipality.boundary, point))
            .order_by(func.ST_Area(Municipality.boundary))
            .limit(1)
        )
    ).scalar_one_or_none()
    if municipality is None:
        return Placement(OUTSIDE_SERVICE_AREA)
    ward = (
        await db.execute(
            select(Ward)
            .where(Ward.municipality_id == municipality.id, func.ST_Covers(Ward.geometry, point))
            .order_by(Ward.code)
            .limit(1)
        )
    ).scalar_one_or_none()
    if ward is None:
        log.info(
            "ward unknown: %.6f,%.6f is in %s but in none of its loaded wards",
            lat,
            lon,
            municipality.code,
        )
        return Placement(WARD_UNKNOWN, municipality.id, municipality.code)
    return Placement(IN_WARD, municipality.id, municipality.code, ward.id, ward.code)


async def is_served(db: AsyncSession, municipality: Municipality) -> bool:
    """Whether a citizen may choose this municipality: once boundaries are loaded, only
    one with a boundary (the service area); before that, any."""
    if municipality.boundary is not None:
        return True
    loaded = await db.scalar(
        select(Municipality.id).where(Municipality.boundary.is_not(None)).limit(1)
    )
    return loaded is None
