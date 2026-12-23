"""Notification settings: which alerts a person gets, and when the phone stays quiet.

The alert engine asks ``allows`` before it files an alert and ``push_allowed`` before
it sends one to the phone:

* a kind the person turned off is not filed at all;
* during quiet hours the alert is filed and shown in the app, but no push is sent,
  unless it is official and the person lets official alerts through (the default);
* with push off, alerts are filed and shown in the app only.
"""

from __future__ import annotations

import uuid
from datetime import datetime, time
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.account.models import UserPreferences

DEFAULTS: dict[str, Any] = {
    "language": "en",
    "push_enabled": True,
    "road_reports": True,
    "official": True,
    "rain": True,
    "report_updates": True,
    "quiet_start": None,
    "quiet_end": None,
    "quiet_allows_official": True,
    "timezone": "Asia/Kathmandu",
}


def view(row: UserPreferences | None) -> dict[str, Any]:
    values = dict(DEFAULTS) if row is None else {key: getattr(row, key) for key in DEFAULTS}
    quiet = None
    if values["quiet_start"] is not None and values["quiet_end"] is not None:
        quiet = {
            "start": values["quiet_start"].strftime("%H:%M"),
            "end": values["quiet_end"].strftime("%H:%M"),
            "allow_official": values["quiet_allows_official"],
        }
    return {
        "language": values["language"],
        "push_enabled": values["push_enabled"],
        "alerts": {
            "road_reports": values["road_reports"],
            "official": values["official"],
            "rain": values["rain"],
            "report_updates": values["report_updates"],
        },
        "quiet_hours": quiet,
        "timezone": values["timezone"],
    }


def category(kind: str, source: str | None) -> str:
    """Which setting an alert falls under."""
    if kind == "RAIN" or source == "RAIN_HEURISTIC":
        return "rain"
    if kind == "OFFICIAL" or source == "OFFICIAL":
        return "official"
    if kind == "REPORT_UPDATE":
        return "report_updates"
    return "road_reports"


def allows(row: UserPreferences | None, kind: str, source: str | None) -> bool:
    if row is None:
        return True
    return bool(getattr(row, category(kind, source)))


def in_quiet_hours(row: UserPreferences | None, now: datetime) -> bool:
    if row is None or row.quiet_start is None or row.quiet_end is None:
        return False
    try:
        zone = ZoneInfo(row.timezone)
    except ZoneInfoNotFoundError:
        zone = ZoneInfo("Asia/Kathmandu")
    local: time = now.astimezone(zone).time().replace(tzinfo=None)
    start, end = row.quiet_start, row.quiet_end
    if start <= end:
        return start <= local < end
    return local >= start or local < end  # over midnight, e.g. 22:00 to 07:00


def push_allowed(
    row: UserPreferences | None, kind: str, source: str | None, now: datetime
) -> str | None:
    """None if the phone may be told now, else why not (stored as the push status)."""
    if row is None:
        return None
    if not row.push_enabled:
        return "PUSH_OFF"
    if in_quiet_hours(row, now):
        if row.quiet_allows_official and category(kind, source) == "official":
            return None
        return "QUIET_HOURS"
    return None


async def load_many(db: Any, user_ids: set[uuid.UUID]) -> dict[uuid.UUID, UserPreferences]:
    from sqlalchemy import select

    if not user_ids:
        return {}
    rows = (
        await db.execute(select(UserPreferences).where(UserPreferences.user_id.in_(user_ids)))
    ).scalars()
    return {row.user_id: row for row in rows}
