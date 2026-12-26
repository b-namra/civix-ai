"""Capture details of report photos: the checks, and what each reader may see.

Everything here is **recorded by the app**, not proof: a phone's clock and GPS can be
wrong or deliberately changed. The checks only point staff at photos worth a second
look; a report is never refused because of them.

* ``time_check``: ``ok`` when the photo was taken within ``TIME_WINDOW`` of when the
  server received it; ``sent_later`` when the app says it kept the report offline and
  the photo is older (not newer) than that; ``mismatch`` otherwise; ``unknown`` when
  the app recorded no time.
* ``distance_m``: metres between where the photo was taken and the report's pin.
  ``far_from_pin`` when that is more than ``FAR_FROM_PIN_M`` plus the phone's own
  accuracy estimate.

Staff see everything, with the road and ward at the photo's position. The citizen
who sent the report sees everything about their own photos. The public sees only the
day the photo was taken and the road's name, never a position.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.infrastructure.config import settings

TIME_WINDOW = timedelta(minutes=10)
FAR_FROM_PIN_M = 100.0
#: Says how far the details can be trusted; the apps show it as "Recorded by the app".
BASIS = "RECORDED_BY_APP"
_EARTH_M = 6_371_008.8


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in metres."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * _EARTH_M * math.asin(min(1.0, math.sqrt(a)))


@dataclass(frozen=True)
class Checks:
    time_check: str
    distance_m: float | None
    far_from_pin: bool


def time_check(captured_at: datetime | None, received_at: datetime, sent_later: bool) -> str:
    if captured_at is None:
        return "unknown"
    gap = received_at - captured_at
    if abs(gap) <= TIME_WINDOW:
        return "ok"
    if sent_later and gap > timedelta(0):
        return "sent_later"
    return "mismatch"


def checks(
    *,
    captured_at: datetime | None,
    latitude: float | None,
    longitude: float | None,
    accuracy_m: float | None,
    received_at: datetime,
    sent_later: bool,
    pin_latitude: float,
    pin_longitude: float,
) -> Checks:
    distance = (
        None
        if latitude is None or longitude is None
        else distance_m(latitude, longitude, pin_latitude, pin_longitude)
    )
    far = distance is not None and distance > FAR_FROM_PIN_M + (accuracy_m or 0.0)
    return Checks(time_check(captured_at, received_at, sent_later), distance, far)


def _ward(link: Any, wards: dict[Any, Any]) -> dict[str, Any] | None:
    ward = wards.get(link.capture_ward_id) if link.capture_ward_id else None
    if ward is None:
        return None
    return {"code": ward.code, "name": ward.name, "name_ne": ward.name_ne}


def full_view(link: Any, wards: dict[Any, Any]) -> dict[str, Any]:
    """Everything recorded about one photo: for staff, and for the citizen who sent it."""
    position = (
        None
        if link.capture_latitude is None
        else {
            "latitude": link.capture_latitude,
            "longitude": link.capture_longitude,
            "accuracy_m": link.capture_accuracy_m,
        }
    )
    return {
        "basis": BASIS,
        "source": link.capture_source,
        "captured_at": link.captured_at,
        "received_at": link.received_at,
        "position": position,
        "heading": link.capture_heading,
        "road_name": link.capture_road_name,
        "ward": _ward(link, wards),
        "checks": {
            "time_ok": None
            if link.capture_time_check == "unknown"
            else link.capture_time_check in ("ok", "sent_later"),
            "time_check": link.capture_time_check,
            "distance_m": None
            if link.capture_distance_m is None
            else round(link.capture_distance_m, 1),
            "far_from_pin": link.capture_far_from_pin,
        },
    }


def public_view(link: Any) -> dict[str, Any]:
    """Only the day the photo was taken (in the city's time) and the road's name."""
    taken_on = None
    if link.captured_at is not None:
        taken_on = link.captured_at.astimezone(ZoneInfo(settings.display_timezone)).date()
    return {"taken_on": taken_on, "road_name": link.capture_road_name}


__all__ = [
    "BASIS",
    "FAR_FROM_PIN_M",
    "TIME_WINDOW",
    "Checks",
    "checks",
    "distance_m",
    "full_view",
    "public_view",
    "time_check",
    "wards_by_id",
]


async def wards_by_id(db: Any, ids: Any) -> dict[Any, Any]:
    """The wards named by ``ids`` (None skipped), keyed by id."""
    from sqlalchemy import select

    from app.domain.core_models import Ward

    wanted = sorted({i for i in ids if i is not None})
    if not wanted:
        return {}
    rows = await db.scalars(select(Ward).where(Ward.id.in_(wanted)))
    return {w.id: w for w in rows.all()}


async def place_names(db: Any, points: list[tuple[float, float]]) -> list[tuple[str | None, Any]]:
    """The named road (on it, or the nearest within reach) and the ward id at each
    ``(lat, lon)``, from the imported map and boundaries. Unknown parts are None."""
    if not points:
        return []
    from app.overview.areas import locate
    from app.places.describe import describe_points

    described = await describe_points(db, points)
    areas = await locate(db, [(str(i), lat, lon) for i, (lat, lon) in enumerate(points)])
    out: list[tuple[str | None, Any]] = []
    for i, found in enumerate(described):
        road = found.road or found.near_road
        _, ward_id = areas.get(str(i), (None, None))
        out.append((road.name if road else None, ward_id))
    return out
