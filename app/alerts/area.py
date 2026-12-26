"""Official area alerts: who they reach, sending them, and their CAP form.

An area alert goes to everyone whose AREA subscription overlaps the alert's area
(each person once), in the app's alert list and live stream and by push, unless
they turned official alerts off. Quiet hours let official alerts through unless the
person chose otherwise. Official alerts are not held back by the hourly limit.
Trip subscriptions are not matched by area.

Each person's copy carries the alert's state now (``citizen_state``). When staff end
an alert, or it runs out, every copy is updated on the live stream (an
``alert_update`` event), and a person whose phone was told about it gets a short
"Ended" push. A run-out alert gets no push: its end time was in the first one.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Any

from geoalchemy2 import Geography
from geoalchemy2.shape import to_shape
from sqlalchemy import cast, func, or_, select
from sqlalchemy.dialects.postgresql import UUID as PgUUID
from sqlalchemy.ext.asyncio import AsyncSession

from app.account import preferences
from app.alerts import cap, templates
from app.alerts.area_models import AreaAlert
from app.alerts.engine import STATE_LABELS, AlertWriter, Publish, alert_view
from app.alerts.models import AlertSubscription, PushDevice, UserAlert
from app.alerts.push import PushDelivery, PushMessage
from app.roadevidence.rules import DEFAULT_PARAMS

logger = logging.getLogger(__name__)

KIND = "OFFICIAL"
SOURCE = "OFFICIAL"
EDITABLE = frozenset({"DRAFT", "SCHEDULED", "SENT"})


def _overlaps(geometry: Any) -> Any:
    """AREA subscriptions whose circle touches the alert's area."""
    centre = func.ST_SetSRID(
        func.ST_MakePoint(AlertSubscription.center_lon, AlertSubscription.center_lat), 4326
    )
    shape: Any = geometry if hasattr(geometry, "wkt") else to_shape(geometry)
    target = func.ST_GeomFromText(shape.wkt, 4326)
    return func.ST_DWithin(
        cast(target, Geography), cast(centre, Geography), AlertSubscription.radius_m
    )


async def subscriptions(db: AsyncSession, geometry: Any, now: datetime) -> list[AlertSubscription]:
    """One overlapping subscription per person (their oldest), active and unexpired."""
    rows = (
        await db.scalars(
            select(AlertSubscription)
            .where(
                AlertSubscription.kind == "AREA",
                AlertSubscription.active.is_(True),
                AlertSubscription.center_lat.is_not(None),
                or_(AlertSubscription.expires_at.is_(None), AlertSubscription.expires_at > now),
                _overlaps(geometry),
            )
            .order_by(AlertSubscription.user_id, AlertSubscription.created_at)
        )
    ).all()
    chosen: dict[uuid.UUID, AlertSubscription] = {}
    for sub in rows:
        chosen.setdefault(sub.user_id, sub)
    return list(chosen.values())


async def reach(db: AsyncSession, geometry: Any, now: datetime) -> dict[str, int]:
    """How many people an alert for this area would reach right now."""
    subs = await subscriptions(db, geometry, now)
    people = [s.user_id for s in subs]
    with_push = (
        await db.scalar(
            select(func.count(func.distinct(PushDevice.user_id))).where(
                PushDevice.user_id.in_(people)
            )
        )
        if people
        else 0
    )
    prefs = await preferences.load_many(db, set(people))
    muted = sum(1 for p in people if not preferences.allows(prefs.get(p), KIND, SOURCE))
    return {
        "people": len(people),
        "people_with_push": int(with_push or 0),
        "official_alerts_off": muted,
        "will_receive": len(people) - muted,
    }


def text(alert: AreaAlert) -> templates.AlertText:
    return templates.AlertText(alert.headline_en, alert.headline_ne, alert.body_en, alert.body_ne)


async def deliver(
    db: AsyncSession,
    alert: AreaAlert,
    now: datetime,
    push: PushDelivery,
    publish: Publish | None,
    *,
    again: bool = False,
) -> AlertWriter:
    """File the alert for everyone it reaches; the caller commits, then ``send()``s."""
    writer = AlertWriter(db, now, DEFAULT_PARAMS, push, publish)
    found = await subscriptions(db, alert.geometry, now)
    for sub in found:
        await writer.add(
            sub,
            kind=KIND,
            key=f"area:{alert.id}:v{alert.version}" + (":again" if again else ""),
            text=text(alert),
            source=SOURCE,
            data={
                "area_alert_id": str(alert.id),
                "version": alert.version,
                "severity": alert.severity,
                "expires_at": alert.expires_at.isoformat(),
                "incident_id": str(alert.incident_id) if alert.incident_id else None,
            },
            limited=False,
        )
    alert.delivery = {
        **(alert.delivery or {}),
        "at": now.isoformat(),
        "version": alert.version,
        "people": len(found),
        "filed": writer.outcome.created,
        "official_alerts_off": writer.outcome.muted,
    }
    return writer


async def deliver_due(
    factory: Callable[[], Any], push: PushDelivery, publish: Publish | None, now: datetime
) -> int:
    """Send scheduled alerts whose time has come. Returns how many were sent."""
    sent = 0
    async with factory() as db:
        due = (
            await db.scalars(
                select(AreaAlert)
                .where(AreaAlert.status == "SCHEDULED", AreaAlert.send_at <= now)
                .order_by(AreaAlert.send_at)
                .with_for_update(skip_locked=True)
                .limit(20)
            )
        ).all()
        writers = []
        for alert in due:
            if alert.expires_at <= now:
                alert.status, alert.ended_at, alert.end_reason = "ENDED", now, "Expired unsent"
                continue
            alert.status, alert.sent_at = "SENT", now
            writers.append(await deliver(db, alert, now, push, publish))
            sent += 1
        await db.commit()
        for writer in writers:
            await writer.send()
        await db.commit()
    return sent


def is_live(alert: AreaAlert, now: datetime) -> bool:
    return alert.status == "SENT" and alert.expires_at > now


# ------------------------------------------------------------ the citizen's copy


def citizen_status(alert: AreaAlert | None, now: datetime) -> str:
    """ACTIVE, ENDED (by staff), EXPIRED (ran out) or CANCELLED. A missing alert reads ENDED."""
    if alert is None:
        return "ENDED"
    if alert.status == "CANCELLED":
        return "CANCELLED"
    if alert.status == "ENDED":
        return "ENDED"
    if alert.status == "SENT" and alert.expires_at <= now:
        return "EXPIRED"
    return "ACTIVE"


def citizen_state(alert: AreaAlert, now: datetime) -> dict[str, Any]:
    """The ``area_alert`` part of a person's copy of this alert."""
    status = citizen_status(alert, now)
    ended_at = alert.ended_at if status in {"ENDED", "CANCELLED"} else None
    if status == "EXPIRED":
        ended_at = alert.expires_at
    return {
        "id": str(alert.id),
        "status": status,
        "label": STATE_LABELS[status],
        "in_force": status == "ACTIVE",
        "version": alert.version,
        "sent_at": alert.sent_at.isoformat() if alert.sent_at else None,
        "expires_at": alert.expires_at.isoformat(),
        "ended_at": ended_at.isoformat() if ended_at else None,
        "ends_at": (ended_at or alert.expires_at).isoformat(),
    }


def area_alert_ref() -> Any:
    """SQL: the area alert a person's copy belongs to (NULL for other alerts)."""
    return cast(UserAlert.data["area_alert_id"].astext, PgUUID(as_uuid=True))


async def states_for(
    db: AsyncSession, copies: list[UserAlert], now: datetime
) -> dict[str, dict[str, Any]]:
    """Area alert id -> its state now, for the official copies among ``copies``."""
    ids = {
        (c.data or {}).get("area_alert_id")
        for c in copies
        if c.kind == KIND and (c.data or {}).get("area_alert_id")
    }
    wanted = sorted(uuid.UUID(i) for i in ids if i)
    if not wanted:
        return {}
    rows = (await db.scalars(select(AreaAlert).where(AreaAlert.id.in_(wanted)))).all()
    found = {str(a.id): citizen_state(a, now) for a in rows}
    for missing in {str(i) for i in wanted} - set(found):
        found[missing] = {
            "id": missing,
            "status": "ENDED",
            "label": STATE_LABELS["ENDED"],
            "in_force": False,
            "version": None,
            "sent_at": None,
            "expires_at": None,
            "ended_at": None,
            "ends_at": None,
        }
    return found


def view_with_state(copy: UserAlert, states: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return alert_view(copy, states.get(str((copy.data or {}).get("area_alert_id"))))


#: Push statuses that mean the phone showed the first alert.
PHONE_TOLD = frozenset({"SENT", "LOGGED"})


class EndAnnouncement:
    """Tell everyone a copy reached that the alert is over. Built before commit, sent after."""

    def __init__(
        self,
        copies: list[UserAlert],
        state: dict[str, Any],
        push_to: list[UserAlert],
        alert: AreaAlert,
        push: PushDelivery | None,
        publish: Publish | None,
    ) -> None:
        self.copies, self.state, self.push_to = copies, state, push_to
        self.alert, self._push, self._publish = alert, push, publish

    async def send(self, db: AsyncSession) -> None:
        """Push first (its status is saved on the copy), then the live updates."""
        if self._push is not None:
            for copy in self.push_to:
                try:
                    status = await self._push.send(
                        PushMessage(
                            str(copy.user_id),
                            str(copy.id),
                            f"Ended: {self.alert.headline_en}"[:160],
                            f"समाप्त: {self.alert.headline_ne}"[:160],
                            "This official alert is no longer in force.",
                            "यो आधिकारिक सूचना अब लागू छैन।",
                            {
                                "kind": KIND,
                                "area_alert_id": str(self.alert.id),
                                "status": self.state["status"],
                                "replaces_alert_id": str(copy.id),
                            },
                        )
                    )
                except Exception:
                    logger.warning("End push failed for alert %s", copy.id, exc_info=True)
                    status = "FAILED"
                copy.data = {**(copy.data or {}), "end_push": status}
            await db.commit()
        if self._publish is not None:
            for copy in self.copies:
                await self._publish(
                    {
                        "event": "alert_update",
                        "user_id": str(copy.user_id),
                        "trip_id": None,
                        "alert": alert_view(copy, self.state),
                    }
                )


async def announce_end(
    db: AsyncSession,
    alert: AreaAlert,
    now: datetime,
    push: PushDelivery | None,
    publish: Publish | None,
) -> EndAnnouncement:
    """After ``alert`` was ended, cancelled or ran out: who to tell. The caller commits,
    then ``send()``s. Only an alert ended by staff is pushed, and only to people whose
    phone showed it and who may get a push now."""
    copies = list(
        (
            await db.scalars(
                select(UserAlert)
                .where(UserAlert.kind == KIND, area_alert_ref() == alert.id)
                .order_by(UserAlert.created_at)
            )
        ).all()
    )
    state = citizen_state(alert, now)
    push_to: list[UserAlert] = []
    if state["status"] == "ENDED":
        told = [c for c in copies if c.push_status in PHONE_TOLD]
        prefs = await preferences.load_many(db, {c.user_id for c in told})
        newest: dict[uuid.UUID, UserAlert] = {}
        for copy in told:  # one push per person, for their newest copy
            if preferences.push_allowed(prefs.get(copy.user_id), KIND, SOURCE, now) is None:
                newest[copy.user_id] = copy
        push_to = list(newest.values())
    return EndAnnouncement(copies, state, push_to, alert, push, publish)


async def announce_expired(
    factory: Callable[[], Any], publish: Publish | None, now: datetime
) -> int:
    """Tell the people an alert reached that it ran out (once per alert, no push)."""
    async with factory() as db:
        due = (
            await db.scalars(
                select(AreaAlert)
                .where(
                    AreaAlert.status == "SENT",
                    AreaAlert.expires_at <= now,
                    AreaAlert.delivery["expired_announced_at"].astext.is_(None),
                )
                .order_by(AreaAlert.expires_at)
                .with_for_update(skip_locked=True)
                .limit(50)
            )
        ).all()
        announcements = []
        for alert in due:
            announcements.append(await announce_end(db, alert, now, None, publish))
            alert.delivery = {**(alert.delivery or {}), "expired_announced_at": now.isoformat()}
        await db.commit()
        for announcement in announcements:
            await announcement.send(db)
    return len(due)


def cap_message(alert: AreaAlert, *, sender: str, sender_name: str) -> cap.CapMessage:
    """The alert as CAP 1.2, in both languages."""
    polygon, circle = None, None
    if alert.area_kind == "RADIUS" and alert.center_lat is not None:
        circle = f"{alert.center_lat:.6f},{alert.center_lon:.6f} {(alert.radius_m or 0) / 1000:.3f}"
    else:
        polygon, circle = cap.shape_area(to_shape(alert.geometry))  # type: ignore[arg-type]
    common: dict[str, Any] = {
        "category": alert.category,
        "urgency": alert.urgency,
        "severity": alert.severity,
        "certainty": "Observed",
        "area_desc": alert.area_name,
        "polygon": polygon,
        "circle": circle,
        "expires": alert.expires_at,
        "effective": alert.sent_at or alert.send_at,
        "response_type": "Monitor",
    }
    english = cap.CapInfo(
        language="en",
        event=alert.headline_en[:60],
        headline=alert.headline_en,
        description=alert.body_en,
        **common,
    )
    nepali = cap.CapInfo(
        language="ne",
        event=alert.headline_ne[:60],
        headline=alert.headline_ne,
        description=alert.body_ne,
        **common,
    )
    sent = alert.sent_at or alert.send_at or alert.created_at
    return cap.CapMessage(
        identifier=f"civix-area-{alert.id}-v{alert.version}",
        sender=sender,
        sender_name=sender_name,
        sent=max(sent, alert.updated_at) if alert.status == "SENT" else sent,
        infos=(english, nepali),
    )
