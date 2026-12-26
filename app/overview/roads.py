"""How many roads are not OK right now, how long they are, and a light map layer.

Statuses, worst first, one per stretch:

- ``CLOSED``: an active official closure (``road_updates``, kind CLOSED).
- ``RESTRICTED``: another active official update (vehicle restriction, one-way, slow).
- ``LIKELY_BLOCKED`` and ``CAUTION``: the newest verdict of the road-evidence rules,
  if it is no older than ``rules.Params.trip_alert_verdict_max_age``. Verdicts are
  only written when they change, so an older one is treated as faded.
- ``FLOOD_PRONE``: the risk table ranks the stretch at or above the flood-prone
  percentile (a relative ranking, not a flood probability). It counts as not OK only
  while it is raining on it (``rules.rain_scale`` above 0); without rain it is listed
  in the summary and left off the map layer.

Kilometres and the map layer need the imported road network. Without it, the counts
still come from the database and the kilometres and layer are left out.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.models import RoadUpdate
from app.rain.grid import cell_id_for
from app.roadevidence.flood_prone import LABEL as FLOOD_LABEL
from app.roadevidence.flood_prone import NOTE as FLOOD_NOTE
from app.roadevidence.models import RainCellTotal, RainFeedStatus, RoadAssessmentRow
from app.roadevidence.rules import RainTotals, rain_scale

STATUSES = ("CLOSED", "RESTRICTED", "LIKELY_BLOCKED", "CAUTION")
FLOOD_PRONE = "FLOOD_PRONE"
#: The ``/routing/flood-prone`` layer's default.
FLOOD_PRONE_PERCENTILE = 80
LAYER_MAX_FEATURES = 2000
LAYER_MAX_POINTS = 25


@dataclass
class RoadState:
    stretch_id: str
    status: str
    #: The official update's municipality, for stretches the map can't place.
    municipality_id: Any = None
    rain_scale: float = 0.0
    percentile: int | None = None


@dataclass(frozen=True)
class RainNow:
    available: bool
    cells: dict[str, RainTotals]
    checked_at: datetime | None
    last_success_at: datetime | None

    def totals(self, lat: float, lon: float) -> RainTotals:
        cell = cell_id_for(lat, lon)
        if not self.available or cell is None or cell not in self.cells:
            return RainTotals(0.0, 0.0, available=False)
        return self.cells[cell]


async def rain_now(db: AsyncSession, now: datetime, max_age: timedelta) -> RainNow:
    """The rain-ingest job's totals, unavailable if its last fetch failed or is stale."""
    status = await db.get(RainFeedStatus, 1)
    rows = (await db.execute(select(RainCellTotal))).scalars().all()
    ok = bool(status and status.ok and status.last_success_at)
    if ok and status is not None and status.last_success_at is not None:
        ok = now - status.last_success_at <= max_age
    return RainNow(
        available=ok,
        cells={r.cell_id: RainTotals(r.mm_short, r.mm_long) for r in rows},
        checked_at=status.checked_at if status else None,
        last_success_at=status.last_success_at if status else None,
    )


def _active_official(now: datetime) -> list[Any]:
    return [
        RoadUpdate.starts_at <= now,
        or_(RoadUpdate.ended_at.is_(None), RoadUpdate.ended_at > now),
        or_(RoadUpdate.expected_end_at.is_(None), RoadUpdate.expected_end_at > now),
    ]


async def official_states(db: AsyncSession, now: datetime) -> dict[str, RoadState]:
    rows = (await db.execute(select(RoadUpdate).where(*_active_official(now)))).scalars().all()
    found: dict[str, RoadState] = {}
    for update in rows:
        status = "CLOSED" if update.kind == "CLOSED" else "RESTRICTED"
        for segment in update.segments or ():
            stretch = segment.get("stretch_id")
            if not stretch:
                continue
            known = found.get(stretch)
            if known is None or STATUSES.index(status) < STATUSES.index(known.status):
                found[stretch] = RoadState(stretch, status, update.municipality_id)
    return found


async def verdict_states(db: AsyncSession, now: datetime, max_age: timedelta) -> dict[str, str]:
    """Newest rules verdict per stretch, if LIKELY_BLOCKED or CAUTION and not faded."""
    ranked = (
        select(
            RoadAssessmentRow.road_stretch_id,
            RoadAssessmentRow.status,
            func.row_number()
            .over(
                partition_by=RoadAssessmentRow.road_stretch_id,
                order_by=RoadAssessmentRow.computed_at.desc(),
            )
            .label("n"),
        )
        .where(
            RoadAssessmentRow.computed_at <= now,
            RoadAssessmentRow.computed_at >= now - max_age,
        )
        .subquery()
    )
    result = await db.execute(
        select(ranked.c.road_stretch_id, ranked.c.status).where(
            ranked.c.n == 1, ranked.c.status.in_(("LIKELY_BLOCKED", "CAUTION"))
        )
    )
    return {stretch: status for stretch, status in result.all()}


async def latest_verdict_at(db: AsyncSession) -> datetime | None:
    value: datetime | None = await db.scalar(select(func.max(RoadAssessmentRow.computed_at)))
    return value


def midpoint(stretch: Any) -> tuple[float, float]:
    """(lat, lon) of a stretch's middle vertex."""
    lon, lat = stretch.coords[len(stretch.coords) // 2]
    return lat, lon


#: The flood-prone stretches of one network and one risk table: (key, [(index, percentile)]).
_ranked: tuple[tuple[Any, ...], list[tuple[int, int]]] | None = None


async def _flood_prone_ranked(network: Any, risk: Any) -> list[tuple[int, int]]:
    """Stretch indices at or above the percentile. Read again only when the inputs change."""
    global _ranked
    status = getattr(risk, "status", None)

    def key() -> tuple[Any, ...]:
        # A file source reads its file on first use, so ask after the scan as well.
        return (id(network), id(risk), status()["loaded_at"] if status else None)

    if _ranked is not None and _ranked[0] == key():
        return _ranked[1]
    found: list[tuple[int, int]] = []
    # A database source answers for every stretch in one query; asking stretch by stretch
    # (93,000 queries on the valley map) took about eleven minutes.
    every = await risk.latest_many() if hasattr(risk, "latest_many") else None
    for index, stretch in enumerate(network.stretches):
        reading = every.get(stretch.id) if every is not None else await risk.latest(stretch.id)
        if reading is None or not reading.assessed:
            continue
        percentile = round(100 * min(1.0, max(0.0, reading.risk)))
        if percentile >= FLOOD_PRONE_PERCENTILE:
            found.append((index, percentile))
    _ranked = (key(), found)
    return found


async def flood_prone_states(
    network: Any, risk: Any, rain: RainNow, params: Any
) -> dict[str, RoadState]:
    """Assessed stretches at or above the flood-prone percentile, with their rain scale."""
    if network is None or type(risk).__name__ == "NoRiskSource":
        return {}
    found: dict[str, RoadState] = {}
    for index, percentile in await _flood_prone_ranked(network, risk):
        stretch = network.stretches[index]
        scale = rain_scale(rain.totals(*midpoint(stretch)), params)
        found[stretch.id] = RoadState(
            stretch.id, FLOOD_PRONE, rain_scale=round(scale, 3), percentile=percentile
        )
    return found


def combine(
    official: dict[str, RoadState], verdicts: dict[str, str], flood: dict[str, RoadState]
) -> tuple[dict[str, RoadState], dict[str, RoadState]]:
    """(not-OK stretches with their worst status, every flood-prone stretch)."""
    states = dict(official)
    for stretch, status in verdicts.items():
        if stretch not in states:
            states[stretch] = RoadState(stretch, status)
    for stretch, state in flood.items():
        if stretch not in states and state.rain_scale > 0:
            states[stretch] = state
    return states, flood


def _km(metres: float) -> float:
    return round(metres / 1000, 2)


def summary(
    states: dict[str, RoadState],
    flood: dict[str, RoadState],
    length_m: Callable[[str], float | None] | None,
    rain: RainNow,
) -> dict[str, Any]:
    def length(stretch: str) -> float:
        value = length_m(stretch) if length_m else None
        return value or 0.0

    by_status: dict[str, dict[str, Any]] = {}
    for status in STATUSES:
        chosen = [s for s in states.values() if s.status == status]
        by_status[status] = {
            "count": len(chosen),
            "km": _km(sum(length(s.stretch_id) for s in chosen)) if length_m else None,
        }
    active = [s for s in flood.values() if s.rain_scale > 0]
    by_status[FLOOD_PRONE] = {
        "label": FLOOD_LABEL,
        "note": FLOOD_NOTE,
        "min_percentile": FLOOD_PRONE_PERCENTILE,
        "count": len(flood),
        "km": _km(sum(length(s) for s in flood)) if length_m else None,
        #: Flood-prone stretches where it is raining now, so the ranking has an effect.
        "raining_count": len(active),
        "raining_km": _km(sum(length(s.stretch_id) for s in active)) if length_m else None,
        #: Kilometres weighted by each stretch's rain scale (0 dry, 1 at the thresholds).
        "rain_weighted_km": (
            _km(sum(length(s.stretch_id) * s.rain_scale for s in active)) if length_m else None
        ),
        "rain_available": rain.available,
    }
    return by_status


def _thin(coords: list[tuple[float, float]]) -> list[list[float]]:
    """At most ``LAYER_MAX_POINTS`` points, ends kept, 5 decimals (about a metre)."""
    if len(coords) > LAYER_MAX_POINTS:
        step = (len(coords) - 1) / (LAYER_MAX_POINTS - 1)
        coords = [coords[round(i * step)] for i in range(LAYER_MAX_POINTS)]
    return [[round(lon, 5), round(lat, 5)] for lon, lat in coords]


def layer(network: Any, states: dict[str, RoadState]) -> dict[str, Any]:
    """GeoJSON of the not-OK stretches the network knows, worst first."""
    order = {s: i for i, s in enumerate((*STATUSES, FLOOD_PRONE))}
    features: list[dict[str, Any]] = []
    truncated = False
    ranked = sorted(states.values(), key=lambda s: (order[s.status], -s.rain_scale, s.stretch_id))
    for state in ranked:
        index = network.stretch_index.get(state.stretch_id)
        if index is None:
            continue
        if len(features) >= LAYER_MAX_FEATURES:
            truncated = True
            break
        properties: dict[str, Any] = {
            "road_stretch_id": state.stretch_id,
            "status": state.status,
            "name": network.road_name(index),
        }
        if state.status == FLOOD_PRONE:
            properties.update(percentile=state.percentile, rain_scale=state.rain_scale)
        features.append(
            {
                "type": "Feature",
                "id": state.stretch_id,
                "properties": properties,
                "geometry": {
                    "type": "LineString",
                    "coordinates": _thin(network.stretches[index].coords),
                },
            }
        )
    return {"type": "FeatureCollection", "truncated": truncated, "features": features}
