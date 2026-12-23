"""Official area alerts: who they reach, sending them, and their CAP form.

An area alert goes to everyone whose AREA subscription overlaps the alert's area
(each person once), in the app's alert list and live stream and by push, unless
they turned official alerts off. Quiet hours let official alerts through unless the
person chose otherwise. Official alerts are not held back by the hourly limit.
Trip subscriptions are not matched by area.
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
from sqlalchemy.ext.asyncio import AsyncSession

from app.account import preferences
from app.alerts import cap, templates
from app.alerts.area_models import AreaAlert
from app.alerts.engine import AlertWriter, Publish
from app.alerts.models import AlertSubscription, PushDevice
from app.alerts.push import PushDelivery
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
