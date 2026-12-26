"""Say where a point is in words: its road, or the nearest named road, and its ward.

A road is named only from what the map says (OpenStreetMap). Nothing is invented: a
road with no name in the map is reported as having none, and a missing Nepali name is
left empty so the caller shows the name it has.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.core_models import Municipality, Ward
from app.overview.areas import locate_wards

#: A point is "on" a road when a named road runs within this distance and no unnamed
#: way is clearly closer. Beyond it the point is described as near the named road.
ON_ROAD_M = 25.0
#: The farthest a named road may be and still be offered as "near".
NEAR_ROAD_M = 400.0
#: Tolerance when an unnamed way is about as close as the named road.
TIE_M = 3.0
MAX_POINTS = 100

_ROADS = text(
    """
    SELECT p.k AS k,
           named.name AS name, named.dist AS named_dist,
           anyway.dist AS any_dist
    FROM unnest(CAST(:ks AS int[]), CAST(:lats AS float8[]), CAST(:lons AS float8[]))
         AS p(k, lat, lon)
    LEFT JOIN LATERAL (
        SELECT e.name,
               ST_Distance(e.geometry::geography,
                           ST_SetSRID(ST_MakePoint(p.lon, p.lat), 4326)::geography) AS dist
        FROM routing_edges e
        WHERE e.name IS NOT NULL AND e.name <> ''
        ORDER BY e.geometry <-> ST_SetSRID(ST_MakePoint(p.lon, p.lat), 4326)
        LIMIT 1
    ) named ON true
    LEFT JOIN LATERAL (
        SELECT ST_Distance(e.geometry::geography,
                           ST_SetSRID(ST_MakePoint(p.lon, p.lat), 4326)::geography) AS dist
        FROM routing_edges e
        ORDER BY e.geometry <-> ST_SetSRID(ST_MakePoint(p.lon, p.lat), 4326)
        LIMIT 1
    ) anyway ON true
    """
)

_NAMES = text(
    """
    SELECT name, max(name_en) AS name_en, max(name_ne) AS name_ne
    FROM places WHERE kind = 'road' AND name = ANY(CAST(:names AS text[])) GROUP BY name
    """
)


_DEVANAGARI = re.compile("[\u0900-\u097f]")
_WARD_NUMBER = re.compile(r"(\d+)\s*$")


def split_names(
    name: str, name_en: str | None, name_ne: str | None
) -> tuple[str | None, str | None]:
    """English and Nepali forms of a map name, using only names the map holds.

    A name written in Devanagari is the Nepali name; one in Latin letters is the English
    (romanised) name. The other form stays empty when the map has none.
    """
    if _DEVANAGARI.search(name):
        return name_en, name_ne or name
    return name_en or name, name_ne


def ward_number(name: str) -> int | None:
    """The ward number from a name such as ``Kathmandu-29``."""
    found = _WARD_NUMBER.search(name)
    return int(found.group(1)) if found else None


@dataclass(frozen=True)
class RoadName:
    name: str
    name_en: str | None
    name_ne: str | None
    distance_m: int


@dataclass(frozen=True)
class PointDescription:
    #: The named road the point is on, if there is one.
    road: RoadName | None
    #: Otherwise the nearest named road, when one is close enough.
    near_road: RoadName | None
    municipality: dict[str, Any] | None
    ward: dict[str, Any] | None


async def describe_points(
    db: AsyncSession, points: Sequence[tuple[float, float]]
) -> list[PointDescription]:
    """One description per ``(lat, lon)``, in the same order."""
    if not points:
        return []
    rows = (
        await db.execute(
            _ROADS,
            {
                "ks": list(range(len(points))),
                "lats": [lat for lat, _ in points],
                "lons": [lon for _, lon in points],
            },
        )
    ).mappings()
    roads = {int(r["k"]): r for r in rows}
    names = {r["name"] for r in roads.values() if r["name"]}
    translations: dict[str, Any] = {}
    if names:
        found = (await db.execute(_NAMES, {"names": sorted(names)})).mappings()
        translations = {r["name"]: r for r in found}
    areas = await locate_wards(db, [(str(i), lat, lon) for i, (lat, lon) in enumerate(points)])
    municipalities = {m.id: m for m in (await db.scalars(select(Municipality))).all()}
    wards = {w.id: w for w in (await db.scalars(select(Ward))).all()}

    out: list[PointDescription] = []
    for i in range(len(points)):
        row = roads.get(i)
        road: RoadName | None = None
        near: RoadName | None = None
        if row is not None and row["name"] is not None and row["named_dist"] is not None:
            distance = float(row["named_dist"])
            extra = translations.get(row["name"])
            name_en, name_ne = split_names(
                row["name"],
                extra["name_en"] if extra else None,
                extra["name_ne"] if extra else None,
            )
            found_road = RoadName(
                name=row["name"], name_en=name_en, name_ne=name_ne, distance_m=round(distance)
            )
            any_dist = float(row["any_dist"]) if row["any_dist"] is not None else distance
            if distance <= ON_ROAD_M and distance <= any_dist + TIE_M:
                road = found_road
            elif distance <= NEAR_ROAD_M:
                near = found_road
        municipality_id, ward_id, how = areas.get(str(i), (None, None, None))
        municipality = municipalities.get(municipality_id) if municipality_id else None
        ward = wards.get(ward_id) if ward_id else None
        out.append(
            PointDescription(
                road=road,
                near_road=near,
                municipality=(
                    {
                        "code": municipality.code,
                        "name": municipality.name,
                        "name_ne": municipality.name_ne,
                    }
                    if municipality
                    else None
                ),
                ward=(
                    {
                        "name": ward.name,
                        "name_ne": ward.name_ne,
                        "number": ward_number(ward.name) if ward.name else None,
                        #: IN_WARD, or NEAREST: in a gap between ward outlines, the
                        #: municipality's nearest ward within 300 m.
                        "assigned": how,
                    }
                    if ward
                    else None
                ),
            )
        )
    return out
