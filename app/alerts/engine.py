"""Turns road changes and rain into alerts for the people who follow those places.

The alert job (``app.alerts.worker``) calls :func:`run` every
``settings.alerts_poll_seconds``. Each run:

1. reads road changes since the last run: a stretch whose verdict *changed to*
   LIKELY_BLOCKED or CLOSED (``road_assessments``), and official closures that took
   effect (``road_updates`` of kind CLOSED);
2. reads the rain grid and checks each subscription's cells against the
   reporting-rate thresholds in ``rules.Params`` (a heuristic, not a flood forecast);
3. checks planned trips around their usual departure (``app.alerts.planned``);
4. for each person whose saved area or trip covers it, stores one alert with
   English and Nepali text, unless the same news reached them within
   ``Params.alert_quiet_period`` (so a road flapping between statuses alerts once);
5. sends at most ``Params.alert_user_hourly_limit`` alerts per person per hour live
   and to the phone push interface; the rest are listed as RATE_LIMITED.

A reported verdict alerts as citizen reports, never as a closure. Only official
closures say "closed".
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from sqlalchemy import Text, and_, cast, func, or_, select
from sqlalchemy.dialects.postgresql import ARRAY, array

from app.account import preferences
from app.account.models import UserPreferences
from app.alerts import planned, templates
from app.alerts.models import AlertCursor, AlertSubscription, UserAlert
from app.alerts.push import NoPush, PushDelivery, PushMessage
from app.domain.models import RoadUpdate
from app.infrastructure.config import settings
from app.roadevidence.models import RainCellTotal, RainFeedStatus, RoadAssessmentRow
from app.roadevidence.rules import Params

logger = logging.getLogger(__name__)

ALERT_STATUSES = ("CLOSED", "LIKELY_BLOCKED")
CURSOR = "road_changes"
#: Re-read this much before the cursor, so a row committed late is not missed. Repeats
#: are harmless: the quiet period stops a second alert.
OVERLAP = timedelta(minutes=2)
#: On the very first run, look back only this far: old news is not news.
FIRST_LOOK_BACK = timedelta(minutes=10)

Publish = Callable[[dict[str, Any]], Awaitable[None]]


@dataclass(frozen=True)
class RoadChange:
    stretch_ids: tuple[str, ...]
    status: str  # CLOSED or LIKELY_BLOCKED
    source: str  # OFFICIAL or CITIZEN_REPORTS
    at: datetime
    ref: str
    roads: tuple[str, ...] = ()


@dataclass
class Outcome:
    changes: int = 0
    created: int = 0
    delivered: int = 0
    rate_limited: int = 0
    repeats: int = 0
    rain: int = 0
    planned: int = 0
    #: Not filed: the person turned this kind of alert off.
    muted: int = 0
    #: Scheduled official area alerts sent in this run.
    area_alerts_sent: int = 0
    #: Official area alerts that ran out in this run, announced to the people they reached.
    area_alerts_expired: int = 0
    alert_ids: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------- reading


async def road_changes(db: Any, since: datetime, until: datetime) -> list[RoadChange]:
    changes: list[RoadChange] = []
    rows = (
        (
            await db.execute(
                select(RoadAssessmentRow)
                .where(
                    RoadAssessmentRow.computed_at > since,
                    RoadAssessmentRow.computed_at <= until,
                    RoadAssessmentRow.status.in_(ALERT_STATUSES),
                )
                .order_by(RoadAssessmentRow.computed_at)
            )
        )
        .scalars()
        .all()
    )
    for row in rows:
        before = await db.scalar(
            select(RoadAssessmentRow.status)
            .where(
                RoadAssessmentRow.road_stretch_id == row.road_stretch_id,
                RoadAssessmentRow.computed_at < row.computed_at,
            )
            .order_by(RoadAssessmentRow.computed_at.desc())
            .limit(1)
        )
        if before == row.status:
            continue  # no change, only a new confidence
        official = row.status == "CLOSED"
        changes.append(
            RoadChange(
                (row.road_stretch_id,),
                row.status,
                "OFFICIAL" if official else "CITIZEN_REPORTS",
                row.computed_at,
                f"assessment:{row.id}",
            )
        )

    took_effect = func.greatest(RoadUpdate.starts_at, RoadUpdate.created_at)
    updates = (
        (
            await db.execute(
                select(RoadUpdate).where(
                    RoadUpdate.kind == "CLOSED",
                    RoadUpdate.ended_at.is_(None),
                    RoadUpdate.starts_at <= until,
                    or_(RoadUpdate.expected_end_at.is_(None), RoadUpdate.expected_end_at > until),
                    took_effect > since,
                    took_effect <= until,
                )
            )
        )
        .scalars()
        .all()
    )
    for update in updates:
        stretches = tuple(s["stretch_id"] for s in update.segments if s.get("stretch_id"))
        if stretches:
            changes.append(
                RoadChange(
                    stretches,
                    "CLOSED",
                    "OFFICIAL",
                    max(update.starts_at, update.created_at),
                    f"road_update:{update.id}",
                    tuple(update.road_names or ()),
                )
            )
    return changes


def _active(now: datetime) -> Any:
    return and_(
        AlertSubscription.active.is_(True),
        or_(AlertSubscription.expires_at.is_(None), AlertSubscription.expires_at > now),
    )


# ---------------------------------------------------------------------- writing


class AlertTarget(Protocol):
    """Who an alert is for: a subscription, or a reporter with no subscription."""

    @property
    def user_id(self) -> uuid.UUID: ...

    @property
    def id(self) -> uuid.UUID | None: ...

    @property
    def trip_id(self) -> Any: ...


class AlertWriter:
    """Stores alerts with the quiet period and hourly limit, then sends delivered ones."""

    def __init__(
        self, db: Any, now: datetime, params: Params, push: PushDelivery, publish: Publish | None
    ) -> None:
        self.db, self.now, self.params = db, now, params
        self.push, self.publish = push, publish
        self.outcome = Outcome()
        self._pending: list[tuple[UserAlert, str | None]] = []
        self._prefs: dict[uuid.UUID, UserPreferences | None] = {}

    async def _preferences(self, user_id: uuid.UUID) -> UserPreferences | None:
        if user_id not in self._prefs:
            self._prefs[user_id] = await self.db.get(UserPreferences, user_id)
        return self._prefs[user_id]

    async def add(
        self,
        sub: AlertTarget,
        *,
        kind: str,
        key: str,
        text: templates.AlertText,
        source: str,
        stretch_id: str | None = None,
        status: str | None = None,
        data: dict[str, Any] | None = None,
        limited: bool = True,
    ) -> UserAlert | None:
        """File one alert. ``limited=False`` (official alerts) skips the hourly limit."""
        prefs = await self._preferences(sub.user_id)
        if not preferences.allows(prefs, kind, source):
            self.outcome.muted += 1
            return None
        same = or_(
            UserAlert.created_at > self.now - self.params.alert_quiet_period,
            # The run re-reads a little before its cursor: never alert twice on one change.
            UserAlert.data["ref"].astext == str((data or {}).get("ref")),
        )
        recent = await self.db.scalar(
            select(func.count())
            .select_from(UserAlert)
            .where(UserAlert.user_id == sub.user_id, UserAlert.dedupe_key == key, same)
        )
        if recent:
            self.outcome.repeats += 1
            return None
        sent = await self.db.scalar(
            select(func.count())
            .select_from(UserAlert)
            .where(
                UserAlert.user_id == sub.user_id,
                UserAlert.delivery == "DELIVERED",
                UserAlert.created_at > self.now - timedelta(hours=1),
            )
        )
        # flushed rows count
        delivered = not limited or (sent or 0) < self.params.alert_user_hourly_limit
        alert = UserAlert(
            id=uuid.uuid4(),
            user_id=sub.user_id,
            subscription_id=sub.id,
            kind=kind,
            dedupe_key=key,
            stretch_id=stretch_id,
            status=status,
            source=source,
            title_en=text.title_en,
            title_ne=text.title_ne,
            body_en=text.body_en,
            body_ne=text.body_ne,
            data=data or {},
            delivery="DELIVERED" if delivered else "RATE_LIMITED",
            push_status=(
                preferences.push_allowed(prefs, kind, source, self.now)
                if delivered
                else "HELD_BACK"
            ),
            created_at=self.now,
        )
        self.db.add(alert)
        await self.db.flush()  # the next dedupe check sees it
        self.outcome.created += 1
        self.outcome.alert_ids.append(str(alert.id))
        if delivered:
            self.outcome.delivered += 1
            self._pending.append((alert, sub.trip_id))
        else:
            self.outcome.rate_limited += 1
        return alert

    async def send(self) -> None:
        """After commit: the phone interface, then the live stream."""
        for alert, trip_id in self._pending:
            if alert.push_status in {"PUSH_OFF", "QUIET_HOURS"}:
                # In the app's list and live stream, but not on the phone.
                if self.publish is not None:
                    await self.publish(
                        {
                            "user_id": str(alert.user_id),
                            "trip_id": trip_id,
                            "alert": alert_view(alert),
                        }
                    )
                continue
            try:
                alert.push_status = await self.push.send(
                    PushMessage(
                        str(alert.user_id),
                        str(alert.id),
                        alert.title_en,
                        alert.title_ne,
                        alert.body_en,
                        alert.body_ne,
                        {"kind": alert.kind, "stretch_id": alert.stretch_id},
                    )
                )
            except Exception:
                logger.warning("Push failed for alert %s", alert.id, exc_info=True)
                alert.push_status = "FAILED"
            if self.publish is not None:
                await self.publish(
                    {"user_id": str(alert.user_id), "trip_id": trip_id, "alert": alert_view(alert)}
                )
        self._pending.clear()


#: How an official area alert's state reads, in both languages. EXPIRED reads "Ended".
STATE_LABELS = {
    "ACTIVE": {"en": "Active", "ne": "सक्रिय"},
    "ENDED": {"en": "Ended", "ne": "समाप्त"},
    "EXPIRED": {"en": "Ended", "ne": "समाप्त"},
    "CANCELLED": {"en": "Cancelled", "ne": "रद्द"},
}


def _area_state_at_delivery(alert: UserAlert) -> dict[str, Any] | None:
    """An official area alert's copy as it was when sent: in force until it expires."""
    data = alert.data or {}
    if alert.kind != "OFFICIAL" or not data.get("area_alert_id"):
        return None
    return {
        "id": data["area_alert_id"],
        "status": "ACTIVE",
        "label": STATE_LABELS["ACTIVE"],
        "in_force": True,
        "version": data.get("version"),
        "sent_at": alert.created_at.isoformat(),
        "expires_at": data.get("expires_at"),
        "ended_at": None,
        "ends_at": data.get("expires_at"),
    }


def alert_view(alert: UserAlert, area_state: dict[str, Any] | None = None) -> dict[str, Any]:
    """An alert as the API and the live stream show it.

    ``area_alert`` is set on a copy of an official area alert (kind ``OFFICIAL``): its
    status now (``area_state``, from ``app.alerts.area.citizen_state``), or, without one,
    as it was when sent."""
    return {
        "id": str(alert.id),
        "kind": alert.kind,
        "status": alert.status,
        "source": alert.source,
        "stretch_id": alert.stretch_id,
        "subscription_id": str(alert.subscription_id) if alert.subscription_id else None,
        "title": {"en": alert.title_en, "ne": alert.title_ne},
        "body": {"en": alert.body_en, "ne": alert.body_ne},
        "data": alert.data,
        "delivery": alert.delivery,
        "push_status": alert.push_status,
        "created_at": alert.created_at.isoformat(),
        "read_at": alert.read_at.isoformat() if alert.read_at else None,
        "area_alert": area_state if area_state is not None else _area_state_at_delivery(alert),
    }


# ---------------------------------------------------------------------- the run


async def _road_alerts(db: Any, writer: AlertWriter, changes: list[RoadChange]) -> None:
    for change in changes:
        subs = (
            (
                await db.execute(
                    select(AlertSubscription)
                    .where(
                        _active(writer.now),
                        AlertSubscription.kind != planned.KIND,  # checked by planned.py
                        AlertSubscription.stretch_ids.has_any(
                            cast(array(list(change.stretch_ids)), ARRAY(Text))
                        ),
                    )
                    .order_by(AlertSubscription.created_at)
                )
            )
            .scalars()
            .all()
        )
        for sub in subs:
            covered = set(sub.stretch_ids)
            stretch = next(s for s in change.stretch_ids if s in covered)
            await writer.add(
                sub,
                kind="ROAD_STATUS",
                key=f"road:{stretch}:{change.status}",
                text=templates.road_status(
                    change.status, kind=sub.kind, name=sub.name, roads=list(change.roads)
                ),
                source=change.source,
                stretch_id=stretch,
                status=change.status,
                data={"ref": change.ref, "at": change.at.isoformat()},
            )


async def _rain_alerts(db: Any, writer: AlertWriter) -> None:
    status = await db.get(RainFeedStatus, 1)
    fresh = (
        status is not None
        and status.ok
        and status.last_success_at is not None
        and writer.now - status.last_success_at
        <= timedelta(minutes=settings.rain_feed_max_age_minutes)
    )
    if not fresh:
        return  # no rain data: no rain alerts, and the last known state is kept
    totals = {r.cell_id: r for r in (await db.execute(select(RainCellTotal))).scalars().all()}
    params = writer.params
    windows = (
        ("short", "mm_short", params.rain_report_rate_short_mm, params.rain_short_window),
        ("long", "mm_long", params.rain_report_rate_long_mm, params.rain_long_window),
    )
    subs = (
        (
            await db.execute(
                select(AlertSubscription).where(
                    _active(writer.now), func.jsonb_array_length(AlertSubscription.rain_cells) > 0
                )
            )
        )
        .scalars()
        .all()
    )
    for sub in subs:
        if not planned.in_window_now(sub, writer.now):
            continue  # a planned trip hears about rain only around its departures
        state = dict(sub.rain_state or {})
        alerted = False
        for name, column, threshold, window in windows:
            mm = max((getattr(totals[c], column) for c in sub.rain_cells if c in totals), default=0)
            over = mm >= threshold
            if over and not state.get(name) and not alerted:
                hours = int(window.total_seconds() // 3600)
                made = await writer.add(
                    sub,
                    kind="RAIN",
                    key=f"rain:{sub.id}:{name}",
                    text=templates.rain(
                        kind=sub.kind, name=sub.name, mm=mm, hours=hours, threshold_mm=threshold
                    ),
                    source="RAIN_HEURISTIC",
                    data={"window": name, "mm": round(mm, 1), "threshold_mm": threshold},
                )
                alerted = made is not None
                writer.outcome.rain += int(made is not None)
            state[name] = over
        if state != (sub.rain_state or {}):
            sub.rain_state = state


async def run(
    factory: Callable[[], Any],
    *,
    now: datetime | None = None,
    params: Params | None = None,
    push: PushDelivery | None = None,
    publish: Publish | None = None,
    planner: planned.Planner | None = None,
) -> Outcome:
    now = now or datetime.now(UTC)
    if params is None:
        from app.roadevidence.rule_store import latest
        from app.roadevidence.rule_store import params as stored_params

        async with factory() as db:
            row = await latest(db)
        params = stored_params(row.values if row else None)
    async with factory() as db:
        cursor = await db.get(AlertCursor, CURSOR)
        since = (cursor.position - OVERLAP) if cursor else (now - FIRST_LOOK_BACK)
        seen = set(cursor.seen or []) if cursor else set()
        read = await road_changes(db, since, now)
        changes = [c for c in read if c.ref not in seen]
        writer = AlertWriter(db, now, params, push or NoPush(), publish)
        writer.outcome.changes = len(changes)
        await _road_alerts(db, writer, changes)
        writer.outcome.planned = await planned.planned_alerts(db, writer, planner)
        await _rain_alerts(db, writer)
        recent = sorted({c.ref for c in read if c.at > now - 2 * OVERLAP})
        if cursor is None:
            db.add(AlertCursor(name=CURSOR, position=now, seen=recent))
        else:
            cursor.position = max(cursor.position, now)
            cursor.seen = recent
        await db.commit()
        await writer.send()
        await db.commit()  # the push statuses
    from app.alerts import area  # imports this module

    writer.outcome.area_alerts_sent = await area.deliver_due(
        factory, push or NoPush(), publish, now
    )
    writer.outcome.area_alerts_expired = await area.announce_expired(factory, publish, now)
    return writer.outcome
