"""Public incidents counted on a fixed grid, with sparse cells hidden.

A cell is a square of about ``settings.overview_heatmap_cell_m`` metres. The grid is
fixed by the server (not chosen by the caller), so two requests can't be laid over
each other with different cell sizes to narrow down where one incident is. Cells
with fewer than ``MIN_CELL_COUNT`` incidents are left out entirely. Nothing about an
individual incident is returned: no id, no location, no reporter, no text.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import IncidentCategory, IncidentStatus, PublicVisibilityState
from app.domain.models import Incident
from app.infrastructure.config import settings

#: A cell with fewer incidents than this is not shown.
MIN_CELL_COUNT = 3
METRES_PER_DEGREE = 111_320.0
WINDOWS = {"24h": timedelta(hours=24), "7d": timedelta(days=7), "30d": timedelta(days=30)}

#: Public, still-open incidents. Private, suppressed, resolved and dismissed ones are out.
OPEN_PUBLIC_STATES = (
    PublicVisibilityState.COMMUNITY_REPORTED,
    PublicVisibilityState.AI_PROVISIONAL,
    PublicVisibilityState.VERIFIED_PUBLIC,
    PublicVisibilityState.PUBLIC_ALERT,
)
CLOSED_STATUSES = (IncidentStatus.RESOLVED, IncidentStatus.DISMISSED)


@dataclass(frozen=True)
class Grid:
    cell_m: float
    dlat: float
    dlon: float

    @classmethod
    def from_settings(cls) -> Grid:
        bounds = settings.routing_bounds
        ref_lat = (bounds["south"] + bounds["north"]) / 2
        cell_m = float(settings.overview_heatmap_cell_m)
        dlat = cell_m / METRES_PER_DEGREE
        dlon = cell_m / (METRES_PER_DEGREE * math.cos(math.radians(ref_lat)))
        return cls(cell_m, dlat, dlon)

    def cell(self, row: int, col: int) -> dict[str, Any]:
        south, west = row * self.dlat, col * self.dlon
        return {
            "cell_id": f"g{row}_{col}",
            "center": {
                "lat": round(south + self.dlat / 2, 5),
                "lon": round(west + self.dlon / 2, 5),
            },
            "bounds": {
                "south": round(south, 5),
                "west": round(west, 5),
                "north": round(south + self.dlat, 5),
                "east": round(west + self.dlon, 5),
            },
        }


def open_public_incidents() -> list[Any]:
    """WHERE clauses for an incident the public can see and that is still open."""
    return [
        Incident.public_visibility_status.in_(OPEN_PUBLIC_STATES),
        Incident.status.not_in(CLOSED_STATUSES),
    ]


async def counts(
    db: AsyncSession,
    grid: Grid,
    now: datetime,
    window: timedelta,
    category: IncidentCategory | None,
) -> list[tuple[int, int, str, int]]:
    """(row, col, category, count) for open public incidents seen within ``window``."""
    lat, lon = func.ST_Y(Incident.location), func.ST_X(Incident.location)
    row = func.floor(lat / grid.dlat).label("row")
    col = func.floor(lon / grid.dlon).label("col")
    seen = func.coalesce(Incident.last_seen_at, Incident.updated_at)
    query = (
        select(row, col, Incident.canonical_category, func.count())
        .where(*open_public_incidents(), Incident.location.is_not(None), seen >= now - window)
        .group_by(row, col, Incident.canonical_category)
    )
    if category is not None:
        query = query.where(Incident.canonical_category == category)
    result = await db.execute(query)
    return [(int(r), int(c), _value(cat), int(n)) for r, c, cat, n in result.all()]


def _value(category: Any) -> str:
    return category.value if hasattr(category, "value") else str(category)


def aggregate(
    rows: Iterable[tuple[int, int, str, int]], grid: Grid, min_count: int = MIN_CELL_COUNT
) -> dict[str, Any]:
    """Turn per-category grid counts into shown cells, hiding any with under ``min_count``."""
    cells: dict[tuple[int, int], dict[str, int]] = {}
    for row, col, category, count in rows:
        bucket = cells.setdefault((row, col), {})
        bucket[category] = bucket.get(category, 0) + count
    shown: list[dict[str, Any]] = []
    hidden = 0
    for (row, col), by_category in cells.items():
        total = sum(by_category.values())
        if total < min_count:
            hidden += 1
            continue
        shown.append(
            {
                **grid.cell(row, col),
                "count": total,
                "by_category": dict(sorted(by_category.items())),
            }
        )
    top = max((c["count"] for c in shown), default=0)
    for cell in shown:
        # Log-scaled against the busiest shown cell, so one hot spot doesn't wash out the rest.
        cell["intensity"] = round(math.log1p(cell["count"]) / math.log1p(top), 3) if top else 0.0
    shown.sort(key=lambda c: (-c["count"], c["cell_id"]))
    return {
        "cell_m": round(grid.cell_m),
        "min_cell_count": min_count,
        "cells": shown,
        "hidden_cells": hidden,
    }
