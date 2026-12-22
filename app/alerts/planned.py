"""Planned trips a person follows: an origin, a destination, a vehicle and a usual time.

A planned trip is saved once (``POST /alerts/subscriptions`` with ``kind: PLANNED``).
Its normal route (no road problems) is worked out then, and the stretches it uses are
stored with the subscription. Around each usual departure, from
``before_minutes`` before it until ``after_minutes`` after it, the alert job checks
those stretches every run. If one is CLOSED (an official closure, or a rules verdict
of CLOSED) or LIKELY_BLOCKED (citizen reports), the person gets one alert for that
departure, with how much longer the trip takes on the route planned around it now.

What counts as blocked:

* an official closure in effect (``road_updates`` of kind CLOSED) on a route stretch;
* the latest rules verdict for a route stretch (``road_assessments``), if it is
  CLOSED or LIKELY_BLOCKED and not older than
  ``Params.trip_alert_verdict_max_age`` (a verdict is only written when it changes,
  so an old LIKELY_BLOCKED may have faded since).

The same quiet period and hourly limit as every other alert apply
(``engine.AlertWriter``). A departure gets at most one alert per status: one for
LIKELY_BLOCKED and, if it gets worse, one for CLOSED.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select

from app.alerts import templates
from app.alerts.models import AlertSubscription, UserAlert
from app.domain.models import RoadUpdate
from app.infrastructure.config import settings
from app.roadevidence.models import RoadAssessmentRow

logger = logging.getLogger(__name__)

KIND = "PLANNED"
DEFAULT_BEFORE_MINUTES = 60
DEFAULT_AFTER_MINUTES = 30
#: Routing errors that mean "no way through now", not a failure to plan.
NO_ROUTE_CODES = {"NO_ROUTE", "NO_SAFE_ROUTE"}


@dataclass(frozen=True)
class Replan:
    """The route planned now, with today's road problems, for a planned trip."""

    found: bool
    duration_seconds: float | None = None
    distance_m: float | None = None


#: Plans the trip now under current road conditions. ``None`` when no planner is set.
Planner = Callable[[dict[str, Any]], Awaitable[Replan]]


def local_zone() -> ZoneInfo:
    return ZoneInfo(settings.display_timezone)


def departure_in_window(plan: dict[str, Any], now: datetime) -> datetime | None:
    """The departure whose alert window holds ``now``, or None.

    The window runs from ``before_minutes`` before the usual departure (local time)
    to ``after_minutes`` after it, on the listed weekdays (0 is Monday). A window may
    cross midnight.
    """
    zone = local_zone()
    hour, minute = (int(x) for x in str(plan["departs_at"]).split(":"))
    days = set(plan.get("days") or range(7))
    before = timedelta(minutes=int(plan.get("before_minutes", DEFAULT_BEFORE_MINUTES)))
    after = timedelta(minutes=int(plan.get("after_minutes", DEFAULT_AFTER_MINUTES)))
    today = now.astimezone(zone).date()
    for day in (today - timedelta(days=1), today, today + timedelta(days=1)):
        if day.weekday() not in days:
            continue
        departs = datetime.combine(day, time(hour, minute), tzinfo=zone)
        if departs - before <= now <= departs + after:
            return departs
    return None


async def blocked_stretches(
    db: Any, stretch_ids: list[str], now: datetime, max_age: timedelta
) -> tuple[dict[str, str], list[str]]:
    """Route stretches that are CLOSED or LIKELY_BLOCKED now, and official road names."""
    found: dict[str, str] = {}
    roads: list[str] = []
    wanted = set(stretch_ids)
    if not wanted:
        return found, roads
    closures = (
        (
            await db.execute(
                select(RoadUpdate).where(
                    RoadUpdate.kind == "CLOSED",
                    RoadUpdate.ended_at.is_(None),
                    RoadUpdate.starts_at <= now,
                    or_(RoadUpdate.expected_end_at.is_(None), RoadUpdate.expected_end_at > now),
                )
            )
        )
        .scalars()
        .all()
    )
    for update in closures:
        hit = [s["stretch_id"] for s in update.segments if s.get("stretch_id") in wanted]
        for stretch in hit:
            found[stretch] = "CLOSED"
        if hit:
            roads.extend(n for n in (update.road_names or ()) if n not in roads)

    latest = (
        select(
            RoadAssessmentRow.road_stretch_id,
            RoadAssessmentRow.status,
            RoadAssessmentRow.computed_at,
            func.row_number()
            .over(
                partition_by=RoadAssessmentRow.road_stretch_id,
                order_by=RoadAssessmentRow.computed_at.desc(),
            )
            .label("n"),
        )
        .where(
            RoadAssessmentRow.road_stretch_id.in_(sorted(wanted)),
            RoadAssessmentRow.computed_at <= now,
        )
        .subquery()
    )
    rows = await db.execute(
        select(latest.c.road_stretch_id, latest.c.status, latest.c.computed_at).where(
            latest.c.n == 1
        )
    )
    for stretch, status, computed_at in rows:
        if status not in ("CLOSED", "LIKELY_BLOCKED") or now - computed_at > max_age:
            continue
        if found.get(stretch) != "CLOSED":
            found[stretch] = status
    return found, roads


async def _already(db: Any, user_id: Any, ref: str) -> bool:
    count = await db.scalar(
        select(func.count())
        .select_from(UserAlert)
        .where(UserAlert.user_id == user_id, UserAlert.data["ref"].astext == ref)
    )
    return bool(count)


async def planned_alerts(db: Any, writer: Any, planner: Planner | None) -> int:
    """Alert people whose planned trip, in its window now, uses a blocked road."""
    now, params = writer.now, writer.params
    subs = (
        (
            await db.execute(
                select(AlertSubscription)
                .where(
                    AlertSubscription.kind == KIND,
                    AlertSubscription.active.is_(True),
                    or_(AlertSubscription.expires_at.is_(None), AlertSubscription.expires_at > now),
                )
                .order_by(AlertSubscription.created_at)
            )
        )
        .scalars()
        .all()
    )
    made = 0
    for sub in subs:
        plan = sub.plan or {}
        departs = departure_in_window(plan, now)
        if departs is None:
            continue
        blocked, roads = await blocked_stretches(
            db, list(sub.stretch_ids), now, params.trip_alert_verdict_max_age
        )
        if not blocked:
            continue
        status = "CLOSED" if "CLOSED" in blocked.values() else "LIKELY_BLOCKED"
        ref = f"planned:{sub.id}:{departs.date().isoformat()}:{status}"
        if await _already(db, sub.user_id, ref):
            continue  # this departure already had this alert: don't plan the route again
        replan: Replan | None = None
        if planner is not None:
            try:
                replan = await planner(plan)
            except Exception:
                logger.warning("Re-planning trip %s failed", sub.id, exc_info=True)
        normal = plan.get("normal_duration_seconds")
        delay = (
            replan.duration_seconds - float(normal)
            if replan is not None
            and replan.found
            and replan.duration_seconds is not None
            and normal is not None
            else None
        )
        affected = sorted(s for s, v in blocked.items() if v == status)
        text = templates.planned_trip(
            status,
            name=sub.name,
            roads=roads,
            departs_local=departs.strftime("%H:%M"),
            delay_minutes=None if delay is None else round(delay / 60),
            no_route=replan is not None and not replan.found,
        )
        alert = await writer.add(
            sub,
            kind="ROAD_STATUS",
            key=f"planned:{sub.id}:{status}",
            text=text,
            source="OFFICIAL" if status == "CLOSED" else "CITIZEN_REPORTS",
            stretch_id=affected[0],
            status=status,
            data={
                "ref": ref,
                "trip": "PLANNED",
                "departs_at": departs.isoformat(),
                "affected_stretches": affected,
                "normal_duration_seconds": normal,
                "reroute_found": None if replan is None else replan.found,
                "reroute_duration_seconds": None if replan is None else replan.duration_seconds,
                "delay_seconds": None if delay is None else round(delay, 1),
            },
        )
        made += int(alert is not None)
    return made


def in_window_now(sub: AlertSubscription, now: datetime) -> bool:
    """A planned trip only gets rain alerts around its departures."""
    return sub.kind != KIND or departure_in_window(sub.plan or {}, now) is not None


def live_planner() -> Planner:
    """Plans with the routing service's current conditions (officials and evidence)."""
    from app.domain.enums import RoutingMode, Vehicle
    from app.routing.service import get_routing_service
    from app.routing.types import RoutePoint

    async def plan_now(plan: dict[str, Any]) -> Replan:
        from app.routing.network import RoutingError

        service = get_routing_service()
        try:
            route = await service.plan(
                RoutePoint(float(plan["origin"]["lat"]), float(plan["origin"]["lon"])),
                RoutePoint(float(plan["destination"]["lat"]), float(plan["destination"]["lon"])),
                RoutingMode(plan.get("mode", "FASTEST")),
                vehicle=Vehicle(plan.get("vehicle", "CAR")),
            )
        except RoutingError as exc:
            if exc.code in NO_ROUTE_CODES:
                return Replan(found=False)
            raise
        return Replan(True, route.duration_seconds, route.distance_m)

    return plan_now


__all__ = [
    "KIND",
    "Planner",
    "Replan",
    "blocked_stretches",
    "departure_in_window",
    "in_window_now",
    "live_planner",
    "planned_alerts",
]
