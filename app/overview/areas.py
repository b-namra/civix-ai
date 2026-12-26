"""The overview by municipality, and by ward where wards are loaded."""

from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.core_models import Municipality, Ward
from app.domain.enums import IncidentCategory
from app.domain.models import Incident
from app.overview.heatmap import open_public_incidents

Place = tuple[uuid.UUID | None, uuid.UUID | None]  # (municipality, ward)

# The ward comes from ``civix_ward_at`` (migration 0027): the covering ward of the
# municipality the point is in, or its nearest ward within 300 m when the point falls in
# a gap between ward outlines; never a ward of another municipality. Where no
# municipality boundary covers the point (boundaries not loaded), a ward outline that
# covers it still names the ward.
_CONTAINS = text(
    """
    SELECT DISTINCT ON (p.k) p.k, m.id AS municipality_id,
           COALESCE(chosen.ward_id, w.id) AS ward_id,
           COALESCE(chosen.how, CASE WHEN w.id IS NOT NULL THEN 'IN_WARD' END) AS how,
           w.municipality_id AS ward_municipality_id
    FROM unnest(CAST(:keys AS text[]), CAST(:lats AS float8[]), CAST(:lons AS float8[]))
         AS p(k, lat, lon)
    LEFT JOIN municipalities m
      ON m.boundary IS NOT NULL
     AND ST_Covers(m.boundary, ST_SetSRID(ST_MakePoint(p.lon, p.lat), 4326))
    LEFT JOIN LATERAL civix_ward_at(m.id, ST_SetSRID(ST_MakePoint(p.lon, p.lat), 4326))
         AS chosen ON m.id IS NOT NULL
    LEFT JOIN wards w
      ON m.id IS NULL
     AND ST_Covers(w.geometry, ST_SetSRID(ST_MakePoint(p.lon, p.lat), 4326))
    ORDER BY p.k, ST_Area(m.boundary), w.code
    """
)


async def locate(db: AsyncSession, points: Sequence[tuple[str, float, float]]) -> dict[str, Place]:
    """Which municipality and ward each (key, lat, lon) falls in, by loaded boundaries."""
    return {k: (m, w) for k, (m, w, _) in (await locate_wards(db, points)).items()}


async def locate_wards(
    db: AsyncSession, points: Sequence[tuple[str, float, float]]
) -> dict[str, tuple[uuid.UUID | None, uuid.UUID | None, str | None]]:
    """As ``locate``, with how the ward was found: ``IN_WARD``, ``NEAREST`` or None."""
    if not points:
        return {}
    result = await db.execute(
        _CONTAINS,
        {
            "keys": [k for k, _, _ in points],
            "lats": [lat for _, lat, _ in points],
            "lons": [lon for _, _, lon in points],
        },
    )
    found: dict[str, tuple[uuid.UUID | None, uuid.UUID | None, str | None]] = {}
    for key, municipality, ward, how, ward_municipality in result.all():
        found[key] = (municipality or ward_municipality, ward, how if ward else None)
    return found


@dataclass
class Tally:
    incidents: Counter[str] = field(default_factory=Counter)
    roads: Counter[str] = field(default_factory=Counter)
    warnings: Counter[str] = field(default_factory=Counter)

    def as_dict(self) -> dict[str, Any]:
        return {
            "open_incidents": {
                "total": sum(self.incidents.values()),
                "by_category": dict(sorted(self.incidents.items())),
            },
            "roads_not_ok": {
                "total": sum(self.roads.values()),
                "by_status": dict(sorted(self.roads.items())),
            },
            "active_warnings": {
                "official_alerts": self.warnings["official_alerts"],
                "scheduled_closures": self.warnings["scheduled_closures"],
                "rain_forecast_cells": self.warnings["rain_forecast_cells"],
            },
        }


class AreaBook:
    """Counts per municipality and per ward, plus what fell outside every boundary."""

    def __init__(self) -> None:
        self.municipalities: dict[uuid.UUID | None, Tally] = defaultdict(Tally)
        self.wards: dict[uuid.UUID, Tally] = defaultdict(Tally)

    def _tallies(self, place: Place) -> list[Tally]:
        municipality, ward = place
        found = [self.municipalities[municipality]]
        if ward is not None:
            found.append(self.wards[ward])
        return found

    def incident(self, place: Place, category: str, count: int) -> None:
        for tally in self._tallies(place):
            tally.incidents[category] += count

    def road(self, place: Place, status: str) -> None:
        for tally in self._tallies(place):
            tally.roads[status] += 1

    def warning(self, place: Place, kind: str) -> None:
        for tally in self._tallies(place):
            tally.warnings[kind] += 1


async def incident_counts(
    db: AsyncSession, category: IncidentCategory | None
) -> list[tuple[uuid.UUID | None, uuid.UUID | None, str, int]]:
    query = (
        select(
            Incident.municipality_id,
            Incident.ward_id,
            Incident.canonical_category,
            func.count(),
        )
        .where(*open_public_incidents())
        .group_by(Incident.municipality_id, Incident.ward_id, Incident.canonical_category)
    )
    if category is not None:
        query = query.where(Incident.canonical_category == category)
    rows = (await db.execute(query)).all()
    return [(m, w, c.value if hasattr(c, "value") else str(c), int(n)) for m, w, c, n in rows]


async def render(db: AsyncSession, book: AreaBook) -> list[dict[str, Any]]:
    municipalities = (await db.execute(select(Municipality))).scalars().all()
    wards = (await db.execute(select(Ward))).scalars().all()
    wards_of: dict[uuid.UUID, list[Ward]] = defaultdict(list)
    for ward in wards:
        wards_of[ward.municipality_id].append(ward)
    areas: list[dict[str, Any]] = []
    for municipality in sorted(municipalities, key=lambda m: m.name):
        tally = book.municipalities.get(municipality.id, Tally())
        loaded = wards_of.get(municipality.id, [])
        placed = municipality.id in book.municipalities
        if municipality.boundary is None and not loaded and not placed:
            continue  # nothing placed here and no boundary to place anything by
        areas.append(
            {
                "municipality": {
                    "code": municipality.code,
                    "name": municipality.name,
                    "name_ne": municipality.name_ne,
                },
                **tally.as_dict(),
                "wards_loaded": bool(loaded),
                "wards": [
                    {
                        "ward": {"code": ward.code, "name": ward.name, "name_ne": ward.name_ne},
                        **book.wards.get(ward.id, Tally()).as_dict(),
                    }
                    for ward in sorted(loaded, key=lambda w: (len(w.code), w.code))
                ]
                if loaded
                else None,
            }
        )
    outside = book.municipalities.get(None)
    if outside is not None:
        areas.append(
            {
                "municipality": None,
                "note": "Outside the service area: not inside any loaded municipality.",
                **outside.as_dict(),
                "wards_loaded": False,
                "wards": None,
            }
        )
    return areas
