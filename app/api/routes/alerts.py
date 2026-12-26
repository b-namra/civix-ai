"""Alerts for signed-in citizens, and the public CAP feed of official alerts.

* ``POST/GET/DELETE /alerts/subscriptions``: follow a saved area (a circle), a live
  trip (a route id from ``POST /routes/plan``), or a planned trip taken at a usual
  time (origin, destination, vehicle, departure; see ``app.alerts.planned``).
* ``GET /alerts``: the signed-in person's alerts, newest first, in English and Nepali.
  ``POST /alerts/{id}/read`` and ``POST /alerts/read-all`` mark them read.
* ``POST /alerts/devices``, ``GET /alerts/devices``, ``POST /alerts/devices/remove``:
  the phones that get push alerts (Expo push tokens; never shown whole or logged).
* ``GET /alerts/events``: Server-Sent Events, an ``alert`` event as each one is sent.
  The trip stream ``GET /routes/{trip_id}/events`` also carries ``alert`` events for
  alerts about that trip.
* ``GET /alerts/cap.xml``: CAP 1.2 messages for OFFICIAL alerts only, in an Atom
  feed; ``GET /alerts/cap/{identifier}.xml``: one message.

Alerts are created by the worker's alert job (``app.alerts.engine``).
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import and_, delete, exists, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.alerts import area, cap, planned
from app.alerts.area_models import AreaAlert
from app.alerts.coverage import area_cells, area_stretches, trip_cells, trip_stretches
from app.alerts.live import get_hub, sse
from app.alerts.models import AlertSubscription, PushDevice, UserAlert
from app.alerts.push import EXPO_TOKEN, mask, provider_name
from app.domain.core_models import Alert, Municipality
from app.domain.enums import ApprovalState, RoutingMode, Vehicle
from app.domain.models import Incident, RoadUpdate
from app.infrastructure.config import settings
from app.infrastructure.database import get_db
from app.roadevidence.rules import DEFAULT_PARAMS
from app.routing.conditions import RoadConditions
from app.routing.network import RoutingError
from app.routing.service import get_routing_service
from app.routing.trip_store import TripStoreError
from app.routing.types import RoutePoint
from app.security.auth import get_principal
from app.security.rbac import Principal
from app.security.sessions import resolve_token

router = APIRouter(tags=["alerts"])

TRIP_DEFAULT_HOURS = 24
#: Phones one person can register for push alerts.
MAX_DEVICES = 10


class PointIn(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class PlanRequest(BaseModel):
    """A trip taken at a usual time. Times are local (``DISPLAY_TIMEZONE``)."""

    origin: PointIn
    destination: PointIn
    vehicle: Vehicle = Vehicle.CAR
    mode: RoutingMode = RoutingMode.FASTEST
    #: Usual departure, "HH:MM", 24-hour, local time.
    departs_at: str = Field(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
    #: Weekdays it is taken, 0 is Monday. Empty or missing: every day.
    days: list[int] = Field(default_factory=list, max_length=7)
    #: Alerts start this long before the usual departure...
    before_minutes: int = Field(default=planned.DEFAULT_BEFORE_MINUTES, ge=0, le=360)
    #: ...and stop this long after it.
    after_minutes: int = Field(default=planned.DEFAULT_AFTER_MINUTES, ge=0, le=360)

    @model_validator(mode="after")
    def _days(self) -> PlanRequest:
        if any(d < 0 or d > 6 for d in self.days) or len(set(self.days)) != len(self.days):
            raise ValueError("days are distinct numbers from 0 (Monday) to 6 (Sunday)")
        return self


class SubscriptionRequest(BaseModel):
    kind: Literal["AREA", "TRIP", "PLANNED"]
    name: str = Field(min_length=1, max_length=80)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    radius_m: float | None = Field(default=None, ge=50)
    trip_id: str | None = Field(default=None, max_length=64)
    #: PLANNED only.
    plan: PlanRequest | None = None
    #: When to stop. A trip stops after 24 hours unless this says otherwise; a planned
    #: trip keeps going until it is removed.
    expires_at: datetime | None = None

    @model_validator(mode="after")
    def _shape(self) -> SubscriptionRequest:
        if self.kind == "AREA":
            if self.latitude is None or self.longitude is None or self.radius_m is None:
                raise ValueError("An area needs latitude, longitude and radius_m")
            if self.radius_m > DEFAULT_PARAMS.alert_area_max_radius_m:
                raise ValueError(
                    f"radius_m can be at most {DEFAULT_PARAMS.alert_area_max_radius_m:.0f}"
                )
        elif self.kind == "TRIP" and not self.trip_id:
            raise ValueError("A trip needs trip_id (the route id from POST /routes/plan)")
        elif self.kind == "PLANNED" and self.plan is None:
            raise ValueError("A planned trip needs plan (origin, destination, departs_at)")
        if self.kind != "PLANNED" and self.plan is not None:
            raise ValueError("plan is only for kind PLANNED")
        return self


def _subscription_view(sub: AlertSubscription) -> dict[str, Any]:
    return {
        "id": str(sub.id),
        "kind": sub.kind,
        "name": sub.name,
        "latitude": sub.center_lat,
        "longitude": sub.center_lon,
        "radius_m": sub.radius_m,
        "trip_id": sub.trip_id,
        "plan": sub.plan,
        "stretches": len(sub.stretch_ids),
        "rain_cells": len(sub.rain_cells),
        "active": sub.active,
        "expires_at": sub.expires_at.isoformat() if sub.expires_at else None,
        "created_at": sub.created_at.isoformat() if sub.created_at else None,
    }


async def _coverage(
    payload: SubscriptionRequest,
) -> tuple[list[str], list[str], dict[str, Any] | None]:
    service = get_routing_service()
    if payload.kind == "PLANNED":
        assert payload.plan is not None
        return await _planned_coverage(service, payload.plan)
    if payload.kind == "AREA":
        assert payload.latitude is not None and payload.longitude is not None
        assert payload.radius_m is not None
        try:
            network = await service.network()
        except RoutingError as exc:
            raise HTTPException(503, detail={"code": exc.code, "message": str(exc)}) from exc
        return (
            area_stretches(network, payload.latitude, payload.longitude, payload.radius_m),
            area_cells(payload.latitude, payload.longitude, payload.radius_m),
            None,
        )
    assert payload.trip_id is not None
    try:
        trip = await service.live.get(payload.trip_id, touch=False)
    except TripStoreError as exc:
        raise HTTPException(503, detail={"code": "TRIP_STORE_UNAVAILABLE"}) from exc
    route = trip.route if trip is not None else service.routes.get(payload.trip_id)
    if route is None:
        raise HTTPException(404, detail="Trip not found. Plan the route again.")
    return trip_stretches(route), trip_cells(route), None


async def _planned_coverage(
    service: Any, plan: PlanRequest
) -> tuple[list[str], list[str], dict[str, Any]]:
    """The normal route (no road problems): its stretches, rain cells and time."""
    try:
        network = await service.network()
        route = network.route(
            RoutePoint(plan.origin.lat, plan.origin.lon),
            RoutePoint(plan.destination.lat, plan.destination.lon),
            vehicle=plan.vehicle,
            mode=plan.mode,
            conditions=RoadConditions(network, [], version="normal"),
            suggest_wait=False,
        )
    except RoutingError as exc:
        status = 503 if exc.code == "ROAD_NETWORK_UNAVAILABLE" else 422
        raise HTTPException(status, detail={"code": exc.code, "message": str(exc)}) from exc
    stored = plan.model_dump(mode="json") | {
        "normal_duration_seconds": round(route.duration_seconds, 1),
        "normal_distance_m": round(route.distance_m, 1),
    }
    return trip_stretches(route), trip_cells(route), stored


@router.post("/alerts/subscriptions", status_code=201)
async def create_subscription(
    payload: SubscriptionRequest,
    principal: Principal = Depends(get_principal),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    now = datetime.now(UTC)
    count = await db.scalar(
        select(func.count())
        .select_from(AlertSubscription)
        .where(
            AlertSubscription.user_id == principal.user_id,
            AlertSubscription.active.is_(True),
            or_(AlertSubscription.expires_at.is_(None), AlertSubscription.expires_at > now),
        )
    )
    if (count or 0) >= DEFAULT_PARAMS.alert_max_subscriptions:
        raise HTTPException(
            409,
            detail={
                "code": "TOO_MANY_SUBSCRIPTIONS",
                "message": "Remove a saved area or trip before adding another.",
            },
        )
    stretches, cells, plan = await _coverage(payload)
    if not stretches:
        raise HTTPException(
            422, detail={"code": "NO_ROADS", "message": "There are no mapped roads there."}
        )
    expires = payload.expires_at
    if payload.kind == "TRIP" and expires is None:
        expires = now + timedelta(hours=TRIP_DEFAULT_HOURS)
    sub = AlertSubscription(
        id=uuid.uuid4(),
        user_id=principal.user_id,
        kind=payload.kind,
        name=payload.name.strip(),
        center_lat=payload.latitude,
        center_lon=payload.longitude,
        radius_m=payload.radius_m,
        trip_id=payload.trip_id,
        plan=plan,
        stretch_ids=stretches,
        rain_cells=cells,
        rain_state={},
        active=True,
        expires_at=expires,
        created_at=now,
    )
    db.add(sub)
    await db.commit()
    return _subscription_view(sub)


@router.get("/alerts/subscriptions")
async def list_subscriptions(
    principal: Principal = Depends(get_principal),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> list[dict[str, Any]]:
    rows = (
        (
            await db.execute(
                select(AlertSubscription)
                .where(
                    AlertSubscription.user_id == principal.user_id,
                    AlertSubscription.active.is_(True),
                )
                .order_by(AlertSubscription.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    return [_subscription_view(r) for r in rows]


@router.delete("/alerts/subscriptions/{subscription_id}", status_code=204)
async def delete_subscription(
    subscription_id: uuid.UUID,
    principal: Principal = Depends(get_principal),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> Response:
    sub = await db.get(AlertSubscription, subscription_id)
    if sub is None or sub.user_id != principal.user_id:
        raise HTTPException(404, detail="Subscription not found")
    sub.active = False  # past alerts keep pointing at it
    await db.commit()
    return Response(status_code=204)


class DeviceRequest(BaseModel):
    #: The Expo push token from the app (``ExponentPushToken[...]``).
    token: str = Field(min_length=20, max_length=255)
    platform: Literal["ios", "android", "web", "unknown"] = "unknown"
    #: The language alerts are sent in on this phone.
    language: Literal["en", "ne"] = "en"

    @model_validator(mode="after")
    def _token(self) -> DeviceRequest:
        if not EXPO_TOKEN.match(self.token):
            raise ValueError("token must be an Expo push token")
        return self


class DeviceRemoval(BaseModel):
    token: str = Field(min_length=20, max_length=255)


def _device_view(device: PushDevice) -> dict[str, Any]:
    return {
        "id": str(device.id),
        "token_hint": mask(device.token),  # never the whole token
        "platform": device.platform,
        "language": device.language,
        "created_at": device.created_at.isoformat(),
        "last_seen_at": device.last_seen_at.isoformat(),
        "last_sent_at": device.last_sent_at.isoformat() if device.last_sent_at else None,
    }


@router.post("/alerts/devices", status_code=201)
async def register_device(
    payload: DeviceRequest,
    principal: Principal = Depends(get_principal),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    """Register this phone for push alerts. A token already registered moves to you."""
    now = datetime.now(UTC)
    device = await db.scalar(select(PushDevice).where(PushDevice.token == payload.token))
    if device is None:
        count = await db.scalar(
            select(func.count())
            .select_from(PushDevice)
            .where(PushDevice.user_id == principal.user_id)
        )
        if (count or 0) >= MAX_DEVICES:
            raise HTTPException(
                409,
                detail={"code": "TOO_MANY_DEVICES", "message": "Remove a phone first."},
            )
        device = PushDevice(id=uuid.uuid4(), token=payload.token, created_at=now)
        db.add(device)
    device.user_id = principal.user_id  # a phone signed in to another account moves over
    device.platform = payload.platform
    device.language = payload.language
    device.last_seen_at = now
    await db.commit()
    return _device_view(device)


@router.get("/alerts/devices")
async def my_devices(
    principal: Principal = Depends(get_principal),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    rows = (
        (
            await db.execute(
                select(PushDevice)
                .where(PushDevice.user_id == principal.user_id)
                .order_by(PushDevice.created_at)
            )
        )
        .scalars()
        .all()
    )
    return {"push_provider": provider_name(), "devices": [_device_view(d) for d in rows]}


@router.post("/alerts/devices/remove", status_code=204)
async def remove_device(
    payload: DeviceRemoval,
    principal: Principal = Depends(get_principal),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> Response:
    """Stop push alerts on this phone (sign-out). Only your own phone can be removed."""
    await db.execute(
        delete(PushDevice).where(
            PushDevice.token == payload.token, PushDevice.user_id == principal.user_id
        )
    )
    await db.commit()
    return Response(status_code=204)


@router.get("/alerts")
async def my_alerts(
    unread_only: bool = False,
    limit: int = Query(default=50, ge=1, le=200),
    before: datetime | None = None,
    state: Literal["all", "active", "ended"] = "all",
    principal: Principal = Depends(get_principal),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    """The signed-in person's alerts, newest first, with how many are unread.

    ``state=active`` leaves out official area alerts that ended, were cancelled or ran
    out, and older copies of one that was sent again; ``state=ended`` lists only those
    that are over. Other alerts have no end and are always "active"."""
    now = datetime.now(UTC)
    query = select(UserAlert).where(UserAlert.user_id == principal.user_id)
    if state != "all":
        live = exists().where(
            AreaAlert.id == area.area_alert_ref(),
            AreaAlert.status == "SENT",
            AreaAlert.expires_at > now,
        )
        newer = aliased(UserAlert)
        replaced = exists().where(
            newer.user_id == UserAlert.user_id,
            newer.kind == area.KIND,
            newer.data["area_alert_id"].astext == UserAlert.data["area_alert_id"].astext,
            newer.created_at > UserAlert.created_at,
        )
        official = UserAlert.kind == area.KIND
        if state == "active":
            query = query.where(or_(~official, and_(live, ~replaced)))
        else:
            query = query.where(official, ~live)
    if unread_only:
        query = query.where(UserAlert.read_at.is_(None))
    if before is not None:
        query = query.where(UserAlert.created_at < before)
    rows = (
        (await db.execute(query.order_by(UserAlert.created_at.desc()).limit(limit))).scalars().all()
    )
    unread = await db.scalar(
        select(func.count())
        .select_from(UserAlert)
        .where(UserAlert.user_id == principal.user_id, UserAlert.read_at.is_(None))
    )
    states = await area.states_for(db, list(rows), now)
    return {"unread": unread or 0, "alerts": [area.view_with_state(r, states) for r in rows]}


@router.post("/alerts/read-all")
async def read_all(
    principal: Principal = Depends(get_principal),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> dict[str, int]:
    result = await db.execute(
        update(UserAlert)
        .where(UserAlert.user_id == principal.user_id, UserAlert.read_at.is_(None))
        .values(read_at=datetime.now(UTC))
    )
    await db.commit()
    return {"marked": int(getattr(result, "rowcount", 0) or 0)}


@router.post("/alerts/{alert_id}/read")
async def read_one(
    alert_id: uuid.UUID,
    principal: Principal = Depends(get_principal),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    alert = await db.get(UserAlert, alert_id)
    if alert is None or alert.user_id != principal.user_id:
        raise HTTPException(404, detail="Alert not found")
    if alert.read_at is None:
        alert.read_at = datetime.now(UTC)
        await db.commit()
    states = await area.states_for(db, [alert], datetime.now(UTC))
    return area.view_with_state(alert, states)


# ---------------------------------------------------------------------- live


async def _stream_user(
    authorization: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> str:
    """The signed-in person, without holding a database connection for the whole stream."""
    token = (
        authorization[7:].strip()
        if authorization and authorization[:7].lower() == "bearer "
        else ""
    )
    identity = await resolve_token(db, token) if token else None
    await db.rollback()
    if identity is None:
        raise HTTPException(
            401,
            detail={"code": "SESSION_EXPIRED", "message": "Your session has ended. Sign in again."},
            headers={"WWW-Authenticate": "Bearer"},
        )
    return str(identity.principal.user_id)


@router.get("/alerts/events")
async def alert_events(request: Request, user_id: str = Depends(_stream_user)) -> StreamingResponse:
    """Server-Sent Events: an ``alert`` event for each alert sent to the signed-in person,
    and an ``alert_update`` event (the whole alert again, same ``id``) when one changes,
    such as an official area alert that ended, was cancelled or ran out."""
    hub = get_hub()
    queue = hub.subscribe(user_id=user_id)

    async def stream() -> AsyncIterator[str]:
        try:
            yield "retry: 3000\n\n"
            yield sse("ready", {"user_id": user_id})
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15)
                except TimeoutError:
                    if await request.is_disconnected():
                        return
                    yield ": keep-alive\n\n"
                    continue
                alert = event["alert"]
                kind = "alert_update" if event.get("event") == "alert_update" else "alert"
                yield sse(kind, alert, alert.get("id"))
        finally:
            hub.unsubscribe(queue)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---------------------------------------------------------------------- CAP


async def _official_messages(db: AsyncSession, now: datetime) -> list[cap.CapMessage]:
    sender, sender_name = settings.cap_sender, settings.cap_sender_name
    messages: list[cap.CapMessage] = []
    rows = (
        await db.execute(
            select(Alert, Incident, Municipality)
            .join(Incident, Alert.incident_id == Incident.id)
            .outerjoin(Municipality, Municipality.id == Incident.municipality_id)
            .where(
                Alert.approval_state == ApprovalState.PUBLISHED,
                Alert.published_at.is_not(None),
                or_(Alert.expires_at.is_(None), Alert.expires_at > now),
            )
            .order_by(Alert.published_at.desc())
            .limit(100)
        )
    ).all()
    for alert, incident, municipality in rows:
        name = municipality.name if municipality is not None else "Kathmandu Valley"
        messages.append(
            cap.from_incident_alert(alert, incident, name, sender=sender, sender_name=sender_name)
        )
    closures = (
        (
            await db.execute(
                select(RoadUpdate)
                .where(
                    RoadUpdate.kind == "CLOSED",
                    RoadUpdate.ended_at.is_(None),
                    RoadUpdate.starts_at <= now,
                    or_(RoadUpdate.expected_end_at.is_(None), RoadUpdate.expected_end_at > now),
                )
                .order_by(RoadUpdate.starts_at.desc())
                .limit(200)
            )
        )
        .scalars()
        .all()
    )
    messages.extend(
        cap.from_road_closure(u, sender=sender, sender_name=sender_name) for u in closures
    )
    from app.alerts.area import cap_message
    from app.alerts.area_models import AreaAlert

    area_alerts = (
        await db.scalars(
            select(AreaAlert)
            .where(AreaAlert.status == "SENT", AreaAlert.expires_at > now)
            .order_by(AreaAlert.sent_at.desc())
            .limit(100)
        )
    ).all()
    messages.extend(cap_message(a, sender=sender, sender_name=sender_name) for a in area_alerts)
    return sorted(messages, key=lambda m: m.sent, reverse=True)


CAP_MEDIA = "application/cap+xml"


@router.get("/alerts/cap.xml", response_class=Response)
async def cap_feed(request: Request, db: AsyncSession = Depends(get_db)) -> Response:  # noqa: B008
    """OFFICIAL alerts only, as CAP 1.2 messages inside an Atom feed."""
    now = datetime.now(UTC)
    messages = await _official_messages(db, now)
    body = cap.atom_feed(
        messages,
        feed_id=f"urn:civix:cap-feed:{settings.cap_sender}",
        self_url=str(request.url),
        now=now,
    )
    return Response(body, media_type="application/atom+xml")


@router.get("/alerts/cap/{identifier}.xml", response_class=Response)
async def cap_message(identifier: str, db: AsyncSession = Depends(get_db)) -> Response:  # noqa: B008
    for message in await _official_messages(db, datetime.now(UTC)):
        if message.identifier == identifier:
            return Response(cap.cap_xml(message), media_type=CAP_MEDIA)
    raise HTTPException(404, detail="No such official alert")
