"""Official area alerts: compose in English and Nepali, preview, see the reach, send.

* ``POST /official/area-alerts``: a draft for a drawn polygon, a ward or a radius.
* ``GET /official/area-alerts``, ``GET /official/area-alerts/{id}``.
* ``PATCH /official/area-alerts/{id}``: edit a draft, a scheduled alert, or the text
  and expiry of a sent one (a new version; ``notify_again`` sends it again).
* ``GET /official/area-alerts/{id}/preview``: the CAP message and the reach now.
* ``POST /official/area-alerts/preview``: the same for an unsaved body.
* ``POST /official/area-alerts/{id}/send``: now, or at ``send_at`` (scheduled).
* ``POST /official/area-alerts/{id}/end``: end a sent alert early, or cancel a
  scheduled one.
* ``POST /incidents/{id}/area-alert``: a draft pre-filled from an incident.
* ``POST /incidents/{id}/closure-draft``: a road update body pre-filled from an
  incident, for ``POST /official/road-updates``. Nothing is created: staff check and
  send it themselves.
* ``GET /alerts/official``: public, the area alerts in force.

Composing needs the right to manage road updates or approve alerts; sending,
scheduling and ending need the right to approve alerts. Everything is audit-logged.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from geoalchemy2 import Geography
from geoalchemy2.shape import from_shape, to_shape
from pydantic import BaseModel, Field, model_validator
from shapely.geometry import Polygon, mapping
from shapely.validation import explain_validity
from sqlalchemy import cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.account.report_updates import ReportNotifier, get_report_notifier
from app.alerts import area, cap
from app.alerts.area_models import AreaAlert
from app.api.incident_access import load_incident
from app.domain.core_models import AuditLog, Ward
from app.domain.models import Incident
from app.domain.report_categories import report_category
from app.infrastructure.config import settings
from app.infrastructure.database import get_db
from app.roadevidence.linking import link_point
from app.routing.service import get_routing_service
from app.security import ward_scope
from app.security.auth import get_principal
from app.security.rbac import Permission, Principal, staff_only

router = APIRouter(tags=["area-alerts"])

MAX_RADIUS_M = 20_000
MAX_POLYGON_POINTS = 200
MAX_AREA_KM2 = 1500.0
MAX_DURATION = timedelta(days=7)
Category = Literal["Safety", "Met", "Transport", "Health", "Env", "Infra", "Other"]
Severity = Literal["Minor", "Moderate", "Severe", "Extreme"]
Urgency = Literal["Immediate", "Expected", "Future"]


@staff_only
def _composer(principal: Principal = Depends(get_principal)) -> Principal:
    if not (
        principal.can(Permission.APPROVE_ALERT) or principal.can(Permission.MANAGE_ROAD_UPDATES)
    ):
        raise HTTPException(status_code=403, detail="Not allowed to compose official alerts")
    return principal


@staff_only
def _approver(principal: Principal = Depends(get_principal)) -> Principal:
    if not principal.can(Permission.APPROVE_ALERT):
        raise HTTPException(status_code=403, detail="Not allowed to send official alerts")
    return principal


class Text(BaseModel):
    headline: str = Field(min_length=3, max_length=160)
    body: str = Field(min_length=3, max_length=1000)


class Texts(BaseModel):
    en: Text
    ne: Text


class Area(BaseModel):
    kind: Literal["POLYGON", "WARD", "RADIUS"]
    name: str | None = Field(default=None, max_length=160)
    #: POLYGON: [[lon, lat], ...], at least 3 points.
    coordinates: list[Annotated[list[float], Field(min_length=2, max_length=2)]] | None = None
    #: WARD: the ward's code in the caller's municipality.
    ward: str | None = Field(default=None, max_length=64)
    #: RADIUS: a centre and a radius in metres.
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)
    radius_m: float | None = Field(default=None, ge=50, le=MAX_RADIUS_M)

    @model_validator(mode="after")
    def _fields(self) -> Area:
        if self.kind == "POLYGON" and not self.coordinates:
            raise ValueError("A polygon needs coordinates")
        if self.kind == "WARD" and not self.ward:
            raise ValueError("A ward area needs the ward code")
        if self.kind == "RADIUS" and None in (self.lat, self.lon, self.radius_m):
            raise ValueError("A radius area needs lat, lon and radius_m")
        return self


class AlertBody(BaseModel):
    area: Area
    text: Texts
    category: Category = "Safety"
    severity: Severity = "Moderate"
    urgency: Urgency = "Expected"
    expires_at: datetime
    send_at: datetime | None = None
    incident_id: uuid.UUID | None = None


class AlertEdit(BaseModel):
    area: Area | None = None
    text: Texts | None = None
    category: Category | None = None
    severity: Severity | None = None
    urgency: Urgency | None = None
    expires_at: datetime | None = None
    send_at: datetime | None = None
    #: For a sent alert: also send the new version to everyone it reaches.
    notify_again: bool = False


class SendBody(BaseModel):
    #: Later than now: schedule it. Omitted: send now.
    send_at: datetime | None = None


class EndBody(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


# ------------------------------------------------------------------ helpers


async def _shape(
    db: AsyncSession, principal: Principal, spec: Area
) -> tuple[Any, str, Ward | None]:
    """(geometry for the database, area name, ward)."""
    if spec.kind == "RADIUS":
        assert spec.lat is not None and spec.lon is not None and spec.radius_m is not None
        point = func.ST_SetSRID(func.ST_MakePoint(spec.lon, spec.lat), 4326)
        wkb: Any = await db.scalar(
            select(
                func.ST_AsBinary(
                    cast(func.ST_Buffer(cast(point, Geography), spec.radius_m), Geography)
                )
            )
        )
        from shapely import wkb as shapely_wkb

        circle = shapely_wkb.loads(bytes(wkb))
        name = spec.name or f"Within {round(spec.radius_m)} m of {spec.lat:.4f}, {spec.lon:.4f}"
        await ward_scope.require_area(db, principal, from_shape(circle, srid=4326))
        return from_shape(circle, srid=4326), name, None
    if spec.kind == "WARD":
        query = select(Ward).where(Ward.code == spec.ward)
        if principal.municipality_id is not None:
            query = query.where(Ward.municipality_id == principal.municipality_id)
        ward = (await db.scalars(query)).first()
        if ward is None:
            raise HTTPException(status_code=404, detail="Unknown ward")
        ward_scope.require_ward(principal, ward)
        return ward.geometry, spec.name or ward.name or f"Ward {ward.code}", ward
    points = [(float(x), float(y)) for x, y in spec.coordinates or []]
    if len(points) > MAX_POLYGON_POINTS or len(points) < 3:
        raise HTTPException(status_code=422, detail="A polygon needs 3 to 200 points")
    if not all(-180 <= x <= 180 and -90 <= y <= 90 for x, y in points):
        raise HTTPException(status_code=422, detail="Coordinates are [lon, lat]")
    polygon = Polygon(points)
    if not polygon.is_valid:
        raise HTTPException(status_code=422, detail=f"Invalid polygon: {explain_validity(polygon)}")
    km2 = await db.scalar(
        select(func.ST_Area(cast(from_shape(polygon, srid=4326), Geography)) / 1e6)
    )
    if km2 is not None and float(km2) > MAX_AREA_KM2:
        raise HTTPException(status_code=422, detail=f"The area is larger than {MAX_AREA_KM2} km²")
    await ward_scope.require_area(db, principal, from_shape(polygon, srid=4326))
    return from_shape(polygon, srid=4326), spec.name or "Drawn area", None


def _times(now: datetime, expires_at: datetime, send_at: datetime | None) -> None:
    start = send_at or now
    if expires_at <= start:
        raise HTTPException(status_code=422, detail="expires_at must come after the send time")
    if expires_at - start > MAX_DURATION:
        raise HTTPException(status_code=422, detail="An alert may last at most 7 days")
    if send_at is not None and send_at > now + timedelta(days=30):
        raise HTTPException(status_code=422, detail="send_at is at most 30 days ahead")


def _audit(
    db: AsyncSession, principal: Principal, alert: AreaAlert, action: str, **new: Any
) -> None:
    db.add(
        AuditLog(
            actor_user_id=principal.user_id,
            municipality_id=alert.municipality_id,
            action=f"area_alert.{action}",
            resource_type="area_alert",
            resource_id=str(alert.id),
            previous_value=None,
            new_value={"status": alert.status, "version": alert.version, **new},
            reason=new.get("reason"),
        )
    )


def _view(alert: AreaAlert, now: datetime) -> dict[str, Any]:
    return {
        "id": str(alert.id),
        "status": alert.status,
        "live": area.is_live(alert, now),
        "version": alert.version,
        "incident_id": str(alert.incident_id) if alert.incident_id else None,
        "area": {
            "kind": alert.area_kind,
            "name": alert.area_name,
            "ward_id": str(alert.ward_id) if alert.ward_id else None,
            "lat": alert.center_lat,
            "lon": alert.center_lon,
            "radius_m": alert.radius_m,
            "geometry": mapping(to_shape(alert.geometry)),  # type: ignore[arg-type]
        },
        "text": {
            "en": {"headline": alert.headline_en, "body": alert.body_en},
            "ne": {"headline": alert.headline_ne, "body": alert.body_ne},
        },
        "category": alert.category,
        "severity": alert.severity,
        "urgency": alert.urgency,
        "send_at": alert.send_at,
        "sent_at": alert.sent_at,
        "expires_at": alert.expires_at,
        "ended_at": alert.ended_at,
        "end_reason": alert.end_reason,
        "delivery": alert.delivery,
        "created_at": alert.created_at,
        "updated_at": alert.updated_at,
    }


async def _get(db: AsyncSession, principal: Principal, alert_id: uuid.UUID) -> AreaAlert:
    alert = await db.get(AreaAlert, alert_id)
    if alert is None or (
        principal.municipality_id is not None and alert.municipality_id != principal.municipality_id
    ):
        raise HTTPException(status_code=404, detail="Alert not found")
    return alert


def _apply_text(alert: AreaAlert, texts: Texts) -> None:
    alert.headline_en, alert.body_en = texts.en.headline.strip(), texts.en.body.strip()
    alert.headline_ne, alert.body_ne = texts.ne.headline.strip(), texts.ne.body.strip()


async def _preview(db: AsyncSession, alert: AreaAlert, now: datetime) -> dict[str, Any]:
    message = area.cap_message(
        alert, sender=settings.cap_sender, sender_name=settings.cap_sender_name
    )
    return {
        "cap_xml": cap.cap_xml(message).decode(),
        "identifier": message.identifier,
        "reach": await area.reach(db, alert.geometry, now),
    }


async def _new(
    db: AsyncSession, principal: Principal, payload: AlertBody, now: datetime
) -> AreaAlert:
    _times(now, payload.expires_at, payload.send_at)
    geometry, name, ward = await _shape(db, principal, payload.area)
    alert = AreaAlert(
        id=uuid.uuid4(),
        municipality_id=principal.municipality_id,
        incident_id=payload.incident_id,
        area_kind=payload.area.kind,
        area_name=name,
        ward_id=ward.id if ward else None,
        center_lat=payload.area.lat,
        center_lon=payload.area.lon,
        radius_m=payload.area.radius_m,
        geometry=geometry,
        category=payload.category,
        severity=payload.severity,
        urgency=payload.urgency,
        status="DRAFT",
        send_at=payload.send_at,
        expires_at=payload.expires_at,
        version=1,
        delivery={},
        created_by=principal.user_id,
        updated_by=principal.user_id,
        created_at=now,
        updated_at=now,
    )
    _apply_text(alert, payload.text)
    return alert


# ------------------------------------------------------------------ routes


@router.post("/official/area-alerts", status_code=201)
async def create_area_alert(
    payload: AlertBody,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(_composer),
) -> dict[str, Any]:
    now = datetime.now(UTC)
    if payload.incident_id is not None:
        await load_incident(db, str(payload.incident_id), principal)
    alert = await _new(db, principal, payload, now)
    db.add(alert)
    await db.flush()
    _audit(db, principal, alert, "create")
    await db.commit()
    return _view(alert, now)


@router.post("/official/area-alerts/preview")
async def preview_unsaved(
    payload: AlertBody,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(_composer),
) -> dict[str, Any]:
    now = datetime.now(UTC)
    alert = await _new(db, principal, payload, now)
    return await _preview(db, alert, now)


@router.get("/official/area-alerts")
async def list_area_alerts(
    status: list[str] | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(_composer),
) -> list[dict[str, Any]]:
    now = datetime.now(UTC)
    query = select(AreaAlert).order_by(AreaAlert.created_at.desc()).limit(limit)
    if principal.municipality_id is not None:
        query = query.where(AreaAlert.municipality_id == principal.municipality_id)
    if status:
        query = query.where(AreaAlert.status.in_(status))
    return [_view(a, now) for a in (await db.scalars(query)).all()]


@router.get("/official/area-alerts/{alert_id}")
async def get_area_alert(
    alert_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(_composer),
) -> dict[str, Any]:
    return _view(await _get(db, principal, alert_id), datetime.now(UTC))


@router.get("/official/area-alerts/{alert_id}/preview")
async def preview_area_alert(
    alert_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(_composer),
) -> dict[str, Any]:
    now = datetime.now(UTC)
    return await _preview(db, await _get(db, principal, alert_id), now)


@router.patch("/official/area-alerts/{alert_id}")
async def edit_area_alert(
    alert_id: uuid.UUID,
    payload: AlertEdit,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(_composer),
    notifier: ReportNotifier = Depends(get_report_notifier),
) -> dict[str, Any]:
    now = datetime.now(UTC)
    alert = await _get(db, principal, alert_id)
    await ward_scope.require_area(db, principal, alert.geometry)
    if alert.status not in area.EDITABLE or (
        alert.status == "SENT" and not area.is_live(alert, now)
    ):
        raise HTTPException(status_code=409, detail="This alert can no longer be edited")
    sent = alert.status == "SENT"
    if sent and (payload.area is not None or payload.send_at is not None):
        raise HTTPException(
            status_code=409,
            detail="A sent alert's area and send time can't change; end it and send a new one",
        )
    if (sent or alert.status == "SCHEDULED" or payload.notify_again) and not principal.can(
        Permission.APPROVE_ALERT
    ):
        raise HTTPException(
            status_code=403, detail="Not allowed to change a sent or scheduled alert"
        )
    if payload.area is not None:
        geometry, name, ward = await _shape(db, principal, payload.area)
        alert.area_kind, alert.area_name, alert.geometry = payload.area.kind, name, geometry
        alert.ward_id = ward.id if ward else None
        alert.center_lat, alert.center_lon = payload.area.lat, payload.area.lon
        alert.radius_m = payload.area.radius_m
    if payload.text is not None:
        _apply_text(alert, payload.text)
    for name in ("category", "severity", "urgency"):
        value = getattr(payload, name)
        if value is not None:
            setattr(alert, name, value)
    if payload.send_at is not None:
        alert.send_at = payload.send_at
    if payload.expires_at is not None:
        alert.expires_at = payload.expires_at
    _times(
        now if not sent else (alert.sent_at or now),
        alert.expires_at,
        None if sent else alert.send_at,
    )
    if sent:
        alert.version += 1
    alert.updated_by, alert.updated_at = principal.user_id, now
    _audit(db, principal, alert, "edit", notify_again=payload.notify_again)
    writer = None
    if sent and payload.notify_again:
        writer = await area.deliver(db, alert, now, notifier.push, notifier.publish, again=True)
    await db.commit()
    if writer is not None:
        await writer.send()
        await db.commit()
    return _view(alert, now)


@router.post("/official/area-alerts/{alert_id}/send")
async def send_area_alert(
    alert_id: uuid.UUID,
    payload: SendBody,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(_approver),
    notifier: ReportNotifier = Depends(get_report_notifier),
) -> dict[str, Any]:
    now = datetime.now(UTC)
    alert = await _get(db, principal, alert_id)
    await ward_scope.require_area(db, principal, alert.geometry)
    if alert.status not in {"DRAFT", "SCHEDULED"}:
        raise HTTPException(status_code=409, detail=f"This alert is {alert.status.lower()}")
    when = payload.send_at or alert.send_at
    if when is not None and when > now + timedelta(seconds=30):
        _times(now, alert.expires_at, when)
        alert.status, alert.send_at = "SCHEDULED", when
        alert.updated_by, alert.updated_at = principal.user_id, now
        _audit(db, principal, alert, "schedule", send_at=when.isoformat())
        await db.commit()
        return _view(alert, now)
    _times(now, alert.expires_at, None)
    alert.status, alert.sent_at, alert.send_at = "SENT", now, None
    alert.updated_by, alert.updated_at = principal.user_id, now
    writer = await area.deliver(db, alert, now, notifier.push, notifier.publish)
    _audit(db, principal, alert, "send", people=alert.delivery.get("people"))
    await db.commit()
    await writer.send()
    await db.commit()
    return _view(alert, now)


@router.post("/official/area-alerts/{alert_id}/end")
async def end_area_alert(
    alert_id: uuid.UUID,
    payload: EndBody,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(_approver),
    notifier: ReportNotifier = Depends(get_report_notifier),
) -> dict[str, Any]:
    now = datetime.now(UTC)
    alert = await _get(db, principal, alert_id)
    await ward_scope.require_area(db, principal, alert.geometry)
    if alert.status == "SCHEDULED":
        alert.status = "CANCELLED"
    elif area.is_live(alert, now):
        alert.status = "ENDED"
    else:
        raise HTTPException(status_code=409, detail="Only a scheduled or live alert can be ended")
    alert.ended_at, alert.end_reason = now, payload.reason.strip()
    alert.updated_by, alert.updated_at = principal.user_id, now
    _audit(db, principal, alert, "end", reason=alert.end_reason)
    # Everyone it reached sees it end: a live update, and a push where the phone showed it.
    announcement = await area.announce_end(db, alert, now, notifier.push, notifier.publish)
    await db.commit()
    await announcement.send(db)
    return _view(alert, now)


# ------------------------------------------------------------- from an incident

#: Words for a pre-filled alert, by report category: (English, Nepali).
WORDS: dict[str, tuple[str, str]] = {
    "road_damage": ("Road damage", "सडक क्षति"),
    "garbage": ("Uncollected garbage", "नउठाइएको फोहोर"),
    "illegal_dumping": ("Illegal dumping", "अवैध फोहोर फाल्ने काम"),
    "waterlogging": ("Waterlogging", "पानी जमेको"),
    "obstruction": ("Road obstruction", "सडक अवरोध"),
    "other": ("Reported problem", "रिपोर्ट गरिएको समस्या"),
}
CAUSES = {
    "waterlogging": "WATERLOGGING",
    "obstruction": "FALLEN_TREE",
    "road_damage": "CONSTRUCTION",
}


def _point(incident: Incident) -> tuple[float, float]:
    stored: Any = incident.location
    if stored is None:
        raise HTTPException(status_code=409, detail="The incident has no location")
    shape = to_shape(stored)
    return shape.y, shape.x


@router.post("/incidents/{incident_id}/area-alert", status_code=201)
async def area_alert_from_incident(
    incident_id: str,
    radius_m: float = Query(default=500, ge=50, le=MAX_RADIUS_M),
    hours: float = Query(default=24, gt=0, le=168),
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(_composer),
) -> dict[str, Any]:
    """A draft for the area around an incident. Staff edit and send it."""
    incident = await load_incident(db, incident_id, principal)
    lat, lon = _point(incident)
    kind = str(report_category(incident.canonical_category) or "other")
    en, ne = WORDS.get(kind, WORDS["other"])
    severity = cap.severity_word(incident.severity_score)
    now = datetime.now(UTC)
    body = AlertBody(
        area=Area(
            kind="RADIUS", lat=lat, lon=lon, radius_m=radius_m, name=f"Near the {en.lower()}"
        ),
        text=Texts(
            en=Text(
                headline=f"{en} reported nearby",
                body=f"The municipality is aware of {en.lower()} in this area. Take care and "
                "use another route if you can.",
            ),
            ne=Text(
                headline=f"नजिकै {ne} रिपोर्ट गरिएको",
                body=f"नगरपालिकालाई यस क्षेत्रमा {ne} बारे जानकारी छ। सावधान रहनुहोस् र सकेसम्म "
                "अर्को बाटो प्रयोग गर्नुहोस्।",
            ),
        ),
        category="Transport"
        if kind in {"road_damage", "waterlogging", "obstruction"}
        else "Safety",
        severity=severity if severity != "Unknown" else "Moderate",  # type: ignore[arg-type]
        urgency="Expected",
        expires_at=now + timedelta(hours=hours),
        incident_id=incident.id,
    )
    alert = await _new(db, principal, body, now)
    db.add(alert)
    await db.flush()
    _audit(db, principal, alert, "create", from_incident=str(incident.id))
    await db.commit()
    return _view(alert, now)


@router.post("/incidents/{incident_id}/closure-draft")
async def closure_draft_from_incident(
    incident_id: str,
    hours: float = Query(default=24, gt=0, le=168),
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(_composer),
) -> dict[str, Any]:
    """A road update body for the nearest road. Nothing is created or sent."""
    incident = await load_incident(db, incident_id, principal)
    lat, lon = _point(incident)
    service = get_routing_service()
    link = await link_point(service, lat, lon, service.evidence_board.params)
    if link.road_stretch_id is None:
        raise HTTPException(
            status_code=409,
            detail={"code": "NO_ROAD_NEARBY", "message": link.message()},
        )
    kind = str(report_category(incident.canonical_category) or "other")
    blocking = kind in {"obstruction", "waterlogging"} and (incident.severity_score or 0) >= 0.7
    now = datetime.now(UTC)
    body: dict[str, Any] = {
        "kind": "CLOSED" if blocking else "SLOW",
        "cause": CAUSES.get(kind, "OTHER"),
        "segments": [{"stretch_id": link.road_stretch_id, "direction": "BOTH"}],
        "starts_at": now.isoformat(),
        "expected_end_at": (now + timedelta(hours=hours)).isoformat(),
        "note": f"{WORDS.get(kind, WORDS['other'])[0]} reported here.",
    }
    if not blocking:
        body["slowdown_factor"] = 1.5
    return {
        "incident_id": str(incident.id),
        "road_update": body,
        "distance_m": None if link.distance_m is None else round(link.distance_m, 1),
        "submit_to": "/official/road-updates",
        "note": "A suggestion only. Check the road and the details before sending it.",
    }


# ------------------------------------------------------------------ public


@router.get("/alerts/official")
async def official_area_alerts(
    response: Response, db: AsyncSession = Depends(get_db)
) -> list[dict[str, Any]]:
    """Official area alerts in force, for everyone. No staff details."""
    now = datetime.now(UTC)
    rows = (
        await db.scalars(
            select(AreaAlert)
            .where(AreaAlert.status == "SENT", AreaAlert.expires_at > now)
            .order_by(AreaAlert.sent_at.desc())
            .limit(100)
        )
    ).all()
    response.headers["Cache-Control"] = "public, max-age=60"
    return [
        {
            "id": str(a.id),
            "version": a.version,
            "area": {
                "name": a.area_name,
                "kind": a.area_kind,
                "geometry": mapping(to_shape(a.geometry)),  # type: ignore[arg-type]
            },
            "text": {
                "en": {"headline": a.headline_en, "body": a.body_en},
                "ne": {"headline": a.headline_ne, "body": a.body_ne},
            },
            "category": a.category,
            "severity": a.severity,
            "urgency": a.urgency,
            "sent_at": a.sent_at,
            "expires_at": a.expires_at,
            "cap_url": f"/alerts/cap/civix-area-{a.id}-v{a.version}.xml",
        }
        for a in rows
    ]


__all__ = ["router"]
