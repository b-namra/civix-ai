"""Public incident drill-down: the problems in view at street level, and one problem's page.

* ``GET /public/incidents?bbox=west,south,east,north``: public incidents in a box no
  wider or taller than ``MAX_BOX_M``. A larger box gets ``too_large: true`` and no
  incidents: the client should show ``/public/map/heatmap`` instead.
* ``GET /public/incidents/{id}``: one public incident with its public timeline,
  office, due date, public notes, staff-approved photos, the after-photo once fixed,
  and a sentence built from these fields (``kind: "auto-summary"``).

Nothing here names or links a reporter, quotes a report, or shows a note or photo
that staff didn't mark public. Positions are rounded to about 50 metres.
"""

from __future__ import annotations

import math
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from geoalchemy2.shape import to_shape
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.public import PUBLIC_PHOTO_SECONDS, PUBLIC_STATES, public_photos
from app.application.dates import day_month_year
from app.domain.core_models import MediaAsset
from app.domain.enums import IncidentStatus
from app.domain.gis_models import RoadSegment
from app.domain.models import Incident, IncidentEvent
from app.domain.report_categories import incident_category, report_category
from app.infrastructure.database import get_db
from app.infrastructure.media_links import signed_download
from app.places.search import nearest_place
from app.services.office_assignment import resolve_office
from app.staff import sla

router = APIRouter(tags=["public"])

MAX_BOX_M = 2000.0
GRID_DEG = 0.0005  # about 50 m
WINDOWS = {
    "24h": timedelta(hours=24),
    "7d": timedelta(days=7),
    "30d": timedelta(days=30),
    "90d": timedelta(days=90),
}
KATHMANDU = ZoneInfo("Asia/Kathmandu")

#: Words for the summary, by report category.
WORDS = {
    "road_damage": "Road damage",
    "garbage": "Uncollected garbage",
    "illegal_dumping": "Illegal dumping",
    "waterlogging": "Waterlogging",
    "obstruction": "A road obstruction",
    "other": "A problem",
}
#: Incident events the public sees, and the step each becomes.
PUBLIC_STEPS = {
    "incident_created": "reported",
    "merge_review_required": "reported",
    "incident_acknowledged": "acknowledged",
    "incident_assigned": "assigned",
    "work_started": "work_started",
    "incident_resolved": "resolved",
    "resolution_confirmed": "confirmed_by_reporter",
    "incident_reopened": "reopened",
    "merge_received": "combined",
}
STEP_ORDER = {
    "reported": 0,
    "combined": 1,
    "verified": 2,
    "acknowledged": 3,
    "assigned": 4,
    "work_started": 5,
    "resolved": 6,
    "confirmed_by_reporter": 7,
    "reopened": 8,
}
STATUS_WORDS = {
    "DETECTED": "is waiting for review",
    "UNVERIFIED": "is waiting for review",
    "VERIFIED": "has been checked by the municipality",
    "ACKNOWLEDGED": "has been accepted by the municipality",
    "ASSIGNED": "has been assigned to a team",
    "IN_PROGRESS": "is being worked on",
    "RESOLVED": "has been marked fixed",
    "REOPENED": "was reopened",
}


def _rounded(incident: Incident) -> tuple[float | None, float | None]:
    stored: Any = incident.location
    if stored is None:
        return None, None
    point = to_shape(stored)
    return (
        round(round(point.y / GRID_DEG) * GRID_DEG, 6),
        round(round(point.x / GRID_DEG) * GRID_DEG, 6),
    )


def _box_metres(west: float, south: float, east: float, north: float) -> tuple[float, float]:
    middle = math.radians((south + north) / 2)
    return (east - west) * 111_320 * math.cos(middle), (north - south) * 110_540


def _band(severity: float | None) -> str:
    return "unknown" if severity is None else sla.band(severity)


@router.get("/public/incidents")
async def public_incidents(
    response: Response,
    bbox: str = Query(max_length=100, description="west,south,east,north"),
    category: list[str] | None = Query(default=None),
    window: Literal["24h", "7d", "30d", "90d"] = "30d",
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    try:
        west, south, east, north = (float(part) for part in bbox.split(","))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="bbox is west,south,east,north") from exc
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise HTTPException(status_code=422, detail="bbox is west,south,east,north")
    width, height = _box_metres(west, south, east, north)
    response.headers["Cache-Control"] = "public, max-age=60"
    if max(width, height) > MAX_BOX_M:
        return {
            "too_large": True,
            "max_box_m": MAX_BOX_M,
            "use_instead": "/public/map/heatmap",
            "message": "Zoom in to see single problems.",
            "incidents": [],
        }
    kinds: set[str] | None = None
    if category:
        kinds = set()
        for value in category:
            wanted = report_category(incident_category(value))
            if wanted is None:
                raise HTTPException(status_code=422, detail=f"Unknown category: {value}")
            kinds.add(str(wanted))
    since = datetime.now(UTC) - WINDOWS[window]
    rows = (
        await db.scalars(
            select(Incident)
            .where(
                Incident.public_visibility_status.in_(PUBLIC_STATES),
                Incident.status != IncidentStatus.DISMISSED,
                func.ST_Intersects(
                    Incident.location, func.ST_MakeEnvelope(west, south, east, north, 4326)
                ),
                or_(
                    Incident.updated_at >= since,
                    Incident.last_seen_at >= since,
                    Incident.status.in_(sorted(sla.OPEN)),
                ),
            )
            .order_by(Incident.last_seen_at.desc().nullslast())
            .limit(500)
        )
    ).all()
    items = []
    for incident in rows:
        kind = str(report_category(incident.canonical_category) or "other")
        if kinds is not None and kind not in kinds:
            continue
        lat, lon = _rounded(incident)
        items.append(
            {
                "id": str(incident.id),
                "category": incident.canonical_category.value,
                "report_category": kind,
                "latitude": lat,
                "longitude": lon,
                "status": incident.status.value,
                "report_count": incident.observation_count,
                "severity_band": _band(incident.severity_score),
                "last_update": max(
                    (t for t in (incident.last_seen_at, incident.updated_at) if t), default=None
                ),
            }
        )
    return {"too_large": False, "window": window, "count": len(items), "incidents": items}


def _day(value: datetime | None) -> str | None:
    return day_month_year(value.astimezone(KATHMANDU)) if value else None


@router.get("/public/incidents/{incident_id}")
async def public_incident_detail(
    incident_id: uuid.UUID, response: Response, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    incident = await db.scalar(
        select(Incident).where(
            Incident.id == incident_id,
            Incident.public_visibility_status.in_(PUBLIC_STATES),
            Incident.status != IncidentStatus.DISMISSED,
        )
    )
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    kind = str(report_category(incident.canonical_category) or "other")
    lat, lon = _rounded(incident)

    place_name = None
    if lat is not None and lon is not None:
        hit = await nearest_place(db, lat, lon)
        place_name = hit.label or hit.name if hit else None
    if place_name is None and incident.road_segment_id is not None:
        road = await db.get(RoadSegment, incident.road_segment_id)
        place_name = road.name if road and road.name else None

    events = (
        await db.scalars(
            select(IncidentEvent)
            .where(IncidentEvent.incident_id == incident.id)
            .order_by(IncidentEvent.timestamp, IncidentEvent.id)
        )
    ).all()
    timeline: list[dict[str, Any]] = []
    notes: list[dict[str, Any]] = []
    due_at = None
    resolved_event = None
    reported = False
    for event in events:
        metadata = event.event_metadata or {}
        if event.event_type == "reporter_note":
            if metadata.get("public") is True:
                notes.append({"at": event.timestamp, "text": event.explanation})
            continue
        if event.event_type == "human_review" and event.new_state == IncidentStatus.VERIFIED.value:
            timeline.append({"step": "verified", "at": event.timestamp})
            continue
        step = PUBLIC_STEPS.get(event.event_type)
        if step is None or (step == "reported" and reported):
            continue
        reported = reported or step == "reported"
        timeline.append({"step": step, "at": event.timestamp})
        if event.event_type == "incident_assigned":
            due_at = sla.parse_due(metadata) or due_at
        if event.event_type == "incident_resolved":
            resolved_event = event
        if event.event_type == "incident_reopened":
            resolved_event = None
    if not reported:
        timeline.insert(
            0, {"step": "reported", "at": incident.first_seen_at or incident.created_at}
        )
    # Steps saved in one transaction share its time; keep them in lifecycle order.
    timeline.sort(key=lambda step: (step["at"], STEP_ORDER.get(step["step"], 50)))

    office_name = None
    office_confirmed = False
    if incident.municipality_id is not None:
        office = await resolve_office(db, incident)
        office_name = office.office.name_en
        office_confirmed = not office.draft

    after_photo = None
    if incident.status is IncidentStatus.RESOLVED and resolved_event is not None:
        asset_id = (resolved_event.event_metadata or {}).get("after_photo_media_asset_id")
        asset = await db.get(MediaAsset, uuid.UUID(str(asset_id))) if asset_id else None
        if asset is not None:
            url, expires = signed_download(
                asset.public_storage_key or asset.storage_key, PUBLIC_PHOTO_SECONDS
            )
            after_photo = {"url": url, "expires_at": expires}

    first = incident.first_seen_at or incident.created_at
    words = WORDS.get(kind, WORDS["other"])
    where = f" near {place_name}" if place_name else ""
    count = incident.observation_count
    sentence = (
        f"{words}{where} was first reported on {_day(first)}"
        f" and has {count} report{'s' if count != 1 else ''}."
    )
    status_text = STATUS_WORDS.get(incident.status.value)
    if status_text:
        sentence += f" It {status_text}"
        working = incident.status in (IncidentStatus.ASSIGNED, IncidentStatus.IN_PROGRESS)
        if office_name and office_confirmed and working:
            sentence += f" by the {office_name}"
        if due_at and incident.status is not IncidentStatus.RESOLVED:
            sentence += f", with a target date of {_day(due_at)}"
        sentence += "."

    response.headers["Cache-Control"] = "public, max-age=60"
    return {
        "id": str(incident.id),
        "category": incident.canonical_category.value,
        "report_category": kind,
        "place_name": place_name,
        "latitude": lat,
        "longitude": lon,
        "first_reported_at": first,
        "report_count": count,
        "status": incident.status.value,
        "severity_band": _band(incident.severity_score),
        "timeline": timeline,
        "responsible_office": {"name": office_name, "confirmed": office_confirmed}
        if office_name
        else None,
        "due_at": due_at if incident.status is not IncidentStatus.RESOLVED else None,
        "public_notes": notes,
        "photos": await public_photos(db, incident.id),
        "after_photo": after_photo,
        "summary": {"kind": "auto-summary", "text": sentence},
    }


__all__ = ["router"]
