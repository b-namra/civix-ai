"""Which municipality and ward a reported point belongs to.

* ``IN_WARD``: inside a loaded ward of the municipality that covers the point.
* ``NEAREST_WARD``: inside the municipality but in none of its ward outlines (the
  outlines leave small gaps, about 0.33 km² of Kathmandu, Basantapur among them), so
  the nearest ward of that same municipality within ``NEAREST_WARD_M`` is used. Never
  a ward of another municipality. The rule is the database's ``civix_ward_at``
  (migration 0027), which incidents use too.
* ``WARD_UNKNOWN``: inside a municipality but no loaded ward covers it or is that
  near (for example Kathmandu wards 24 and 25, whose OSM outlines don't close). The
  municipality takes the report, and its municipal office handles it.
* ``OUTSIDE_SERVICE_AREA``: boundaries are loaded, and the point is outside the
  service area box or outside every municipality.
* ``NO_BOUNDARIES``: no municipality has a boundary yet, so nothing can be placed and
  the caller keeps its old rule (the account's municipality).
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.core_models import Municipality, Ward
from app.infrastructure.config import get_settings

log = logging.getLogger(__name__)

IN_WARD = "IN_WARD"
NEAREST_WARD = "NEAREST_WARD"
#: How far a point in a ward gap may be from a ward of its municipality.
NEAREST_WARD_M = 300.0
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
    chosen = (
        await db.execute(
            text(
                "SELECT ward_id, how FROM civix_ward_at("
                ":m, ST_SetSRID(ST_MakePoint(:lon, :lat), 4326), :max_m)"
            ),
            {"m": municipality.id, "lon": lon, "lat": lat, "max_m": NEAREST_WARD_M},
        )
    ).first()
    ward = await db.get(Ward, chosen.ward_id) if chosen is not None else None
    if ward is None or chosen is None:
        log.info(
            "ward unknown: %.6f,%.6f is in %s but in none of its loaded wards",
            lat,
            lon,
            municipality.code,
        )
        return Placement(WARD_UNKNOWN, municipality.id, municipality.code)
    status = NEAREST_WARD if chosen.how == "NEAREST" else IN_WARD
    return Placement(status, municipality.id, municipality.code, ward.id, ward.code)


async def is_served(db: AsyncSession, municipality: Municipality) -> bool:
    """Whether a citizen may choose this municipality: once boundaries are loaded, only
    one with a boundary (the service area); before that, any."""
    if municipality.boundary is not None:
        return True
    loaded = await db.scalar(
        select(Municipality.id).where(Municipality.boundary.is_not(None)).limit(1)
    )
    return loaded is None
