"""Put the overview together. Every part is an aggregate; no personal data leaves here."""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.core_models import Alert, Municipality
from app.domain.enums import ApprovalState, IncidentCategory
from app.domain.models import Incident, RoadUpdate
from app.infrastructure.config import settings
from app.overview import heatmap, roads
from app.overview.areas import AreaBook, incident_counts, locate, render
from app.overview.forecast import get_forecast_cache
from app.overview.heatmap import OPEN_PUBLIC_STATES, WINDOWS, Grid
from app.roadevidence.rules import DEFAULT_PARAMS, Params
from app.routing.service import get_routing_service

#: Official closures starting within this time are listed as upcoming.
UPCOMING = timedelta(hours=72)
DISCLAIMER = (
    "Aggregates only. Incidents are counted on a fixed grid and cells with fewer than "
    f"{heatmap.MIN_CELL_COUNT} are hidden. Road statuses and rain warnings are estimates "
    "from reports, official updates and forecasts; they don't say a road is safe."
)


def _risk_status(risk: Any) -> dict[str, Any]:
    status = getattr(risk, "status", None)
    if status is None:
        return {"loaded": False, "source": type(risk).__name__}
    try:
        found = status()
    except (OSError, ValueError) as exc:
        return {"loaded": False, "error": type(exc).__name__}
    return {"loaded": bool(found.get("rows")), **found}


async def _scheduled_closures(db: AsyncSession, now: datetime) -> list[tuple[RoadUpdate, str]]:
    rows = (
        await db.execute(
            select(RoadUpdate, Municipality.code)
            .join(Municipality, RoadUpdate.municipality_id == Municipality.id)
            .where(
                RoadUpdate.kind == "CLOSED",
                RoadUpdate.starts_at > now,
                RoadUpdate.starts_at <= now + UPCOMING,
                or_(RoadUpdate.ended_at.is_(None), RoadUpdate.ended_at > RoadUpdate.starts_at),
                or_(
                    RoadUpdate.expected_end_at.is_(None),
                    RoadUpdate.expected_end_at > RoadUpdate.starts_at,
                ),
            )
            .order_by(RoadUpdate.starts_at)
        )
    ).all()
    return [(update, code) for update, code in rows]


async def _official_alerts(db: AsyncSession, now: datetime) -> list[tuple[Alert, Incident]]:
    rows = await db.execute(
        select(Alert, Incident)
        .join(Incident, Alert.incident_id == Incident.id)
        .where(
            Alert.approval_state == ApprovalState.PUBLISHED,
            Alert.published_at.is_not(None),
            Alert.published_at <= now,
            or_(Alert.expires_at.is_(None), Alert.expires_at > now),
            Incident.public_visibility_status.in_(OPEN_PUBLIC_STATES),
        )
        .order_by(Alert.published_at.desc())
        .limit(100)
    )
    return [(alert, incident) for alert, incident in rows.all()]


async def build(
    db: AsyncSession,
    *,
    category: IncidentCategory | None,
    window: str,
    include_layer: bool,
    params: Params = DEFAULT_PARAMS,
    now: datetime | None = None,
) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    service = get_routing_service()
    board = service.evidence_board
    # The overview never waits for the road map. While it loads, everything that comes
    # from the database (closures, alerts, incidents) is still answered, and the road
    # figures are marked as loading so no one reads them as "no closures".
    network = service.network_now()
    roads_loading = network is None and service.network_loading()
    forecast_task = asyncio.create_task(get_forecast_cache().get(params))

    # --- heatmap
    grid = Grid.from_settings()
    cells = heatmap.aggregate(await heatmap.counts(db, grid, now, WINDOWS[window], category), grid)

    # --- roads
    rain = await roads.rain_now(db, now, timedelta(minutes=settings.rain_feed_max_age_minutes))
    official = await roads.official_states(db, now)
    verdicts = await roads.verdict_states(db, now, params.trip_alert_verdict_max_age)
    flood = await roads.flood_prone_states(network, board.risk, rain, params)
    states, flood = roads.combine(official, verdicts, flood)

    def length(stretch: str) -> float | None:
        if network is None:
            return None
        index = network.stretch_index.get(stretch)
        return network.stretches[index].length_m if index is not None else None

    road_summary: dict[str, Any] = {
        "network_available": network is not None,
        "loading": roads_loading,
        "statuses": roads.summary(states, flood, length if network else None, rain),
        "verdict_max_age_hours": params.trip_alert_verdict_max_age.total_seconds() / 3600,
        "layer": roads.layer(network, states) if network is not None and include_layer else None,
    }

    # --- warnings
    closures = await _scheduled_closures(db, now)
    alerts = await _official_alerts(db, now)
    forecast = await forecast_task
    warnings = {
        "scheduled_closures": {
            "within_hours": UPCOMING.total_seconds() / 3600,
            "items": [
                {
                    "id": str(update.id),
                    "kind": update.kind,
                    "cause": update.cause,
                    "road_names": list(update.road_names or ()),
                    "municipality": code,
                    "starts_at": update.starts_at,
                    "expected_end_at": min(
                        (t for t in (update.expected_end_at, update.ended_at) if t), default=None
                    ),
                    "stretches": len(update.segments or ()),
                    "geometry": update.geometry,
                }
                for update, code in closures
            ],
        },
        "official_alerts": [
            {
                "id": str(alert.id),
                "title": (incident.subtype or incident.canonical_category.value).replace("_", " "),
                "body": alert.draft_text,
                "severity": alert.severity,
                "category": incident.canonical_category.value,
                "issued_at": alert.published_at,
                "expires_at": alert.expires_at,
            }
            for alert, incident in alerts
        ],
        "rain_forecast": forecast,
    }

    # --- by area
    book = AreaBook()
    for municipality, ward, cat, count in await incident_counts(db, category):
        book.incident((municipality, ward), cat, count)
    points: list[tuple[str, float, float]] = []
    if network is not None:
        for stretch in states:
            index = network.stretch_index.get(stretch)
            if index is not None:
                points.append((f"s:{stretch}", *roads.midpoint(network.stretches[index])))
    for item in forecast["warnings"]:
        points.append((f"f:{item['cell_id']}", item["center"]["lat"], item["center"]["lon"]))
    where = await locate(db, points)
    for stretch, state in states.items():
        place = where.get(f"s:{stretch}", (None, None))
        if place[0] is None and state.municipality_id is not None:
            place = (state.municipality_id, place[1])
        book.road(place, state.status)
    for _alert, incident in alerts:
        book.warning((incident.municipality_id, incident.ward_id), "official_alerts")
    for update, _ in closures:
        book.warning((update.municipality_id, None), "scheduled_closures")
    for item in forecast["warnings"]:
        book.warning(where.get(f"f:{item['cell_id']}", (None, None)), "rain_forecast_cells")
    areas = await render(db, book)

    # --- freshness
    incidents_at = await db.scalar(
        select(func.max(Incident.updated_at)).where(
            Incident.public_visibility_status.in_(OPEN_PUBLIC_STATES)
        )
    )
    sources = {
        "incidents": {"latest_change_at": incidents_at},
        "road_verdicts": {"latest_at": await roads.latest_verdict_at(db)},
        "official_road_updates": {
            "latest_change_at": await db.scalar(select(func.max(RoadUpdate.updated_at)))
        },
        "official_alerts": {
            "latest_published_at": await db.scalar(select(func.max(Alert.published_at)))
        },
        "rain": {
            "available": rain.available,
            "checked_at": rain.checked_at,
            "last_success_at": rain.last_success_at,
            "max_age_minutes": settings.rain_feed_max_age_minutes,
        },
        "rain_forecast": {
            "available": forecast["available"],
            "checked_at": forecast["checked_at"],
            "last_success_at": forecast["last_success_at"],
        },
        "risk_table": _risk_status(board.risk),
        "road_network": {
            "available": network is not None,
            "import_version": network.info.import_version if network is not None else None,
            "imported_at": network.info.imported_at if network is not None else None,
        },
    }
    return {
        "generated_at": now,
        "cache_seconds": settings.overview_cache_seconds,
        "filters": {"category": category.value if category else None, "window": window},
        "disclaimer": DISCLAIMER,
        "sources": sources,
        "heatmap": cells,
        "roads": road_summary,
        "warnings": warnings,
        "areas": areas,
    }


class OverviewCache:
    """The same answer for every caller for ``overview_cache_seconds``, per filter."""

    def __init__(self) -> None:
        self._entries: dict[tuple[Any, ...], tuple[float, dict[str, Any]]] = {}
        self._lock = asyncio.Lock()

    async def get(self, key: tuple[Any, ...], make: Any) -> dict[str, Any]:
        found = self._entries.get(key)
        if found and time.monotonic() - found[0] < settings.overview_cache_seconds:
            return found[1]
        async with self._lock:
            found = self._entries.get(key)
            if found and time.monotonic() - found[0] < settings.overview_cache_seconds:
                return found[1]
            value: dict[str, Any] = await make()
            if not value.get("roads", {}).get("loading"):  # a "still loading" answer is not kept
                self._entries[key] = (time.monotonic(), value)
            return value

    def clear(self) -> None:
        self._entries.clear()


overview_cache = OverviewCache()
