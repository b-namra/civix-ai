"""Which alerts a person gets, and when their phone stays quiet."""

from __future__ import annotations

from datetime import UTC, datetime, time

from app.account import preferences
from app.account.models import UserPreferences


def _prefs(**values: object) -> UserPreferences:
    row = UserPreferences(**{**preferences.DEFAULTS, **values})
    return row


def test_kinds_map_to_settings() -> None:
    assert preferences.category("RAIN", "RAIN_HEURISTIC") == "rain"
    assert preferences.category("ROAD_STATUS", "OFFICIAL") == "official"
    assert preferences.category("ROAD_STATUS", "CITIZEN_REPORTS") == "road_reports"
    row = _prefs(road_reports=False)
    assert not preferences.allows(row, "ROAD_STATUS", "CITIZEN_REPORTS")
    assert preferences.allows(row, "ROAD_STATUS", "OFFICIAL")
    assert preferences.allows(None, "RAIN", "RAIN_HEURISTIC")  # no settings: everything


def test_quiet_hours_over_midnight_in_the_users_zone() -> None:
    row = _prefs(quiet_start=time(22, 0), quiet_end=time(7, 0))
    # 17:00 UTC is 22:45 in Kathmandu: quiet. 02:00 UTC is 07:45: not quiet.
    late = datetime(2026, 12, 23, 17, 0, tzinfo=UTC)
    morning = datetime(2026, 12, 23, 2, 0, tzinfo=UTC)
    assert preferences.in_quiet_hours(row, late)
    assert not preferences.in_quiet_hours(row, morning)
    assert preferences.push_allowed(row, "ROAD_STATUS", "CITIZEN_REPORTS", late) == "QUIET_HOURS"
    assert preferences.push_allowed(row, "ROAD_STATUS", "OFFICIAL", late) is None  # let through
    strict = _prefs(quiet_start=time(22, 0), quiet_end=time(7, 0), quiet_allows_official=False)
    assert preferences.push_allowed(strict, "ROAD_STATUS", "OFFICIAL", late) == "QUIET_HOURS"
    assert preferences.push_allowed(_prefs(push_enabled=False), "RAIN", None, morning) == "PUSH_OFF"


def test_the_view_has_the_shape_the_app_reads() -> None:
    view = preferences.view(_prefs(quiet_start=time(21, 30), quiet_end=time(6, 0)))
    assert view["quiet_hours"] == {"start": "21:30", "end": "06:00", "allow_official": True}
    assert view["alerts"] == {
        "road_reports": True,
        "official": True,
        "rain": True,
        "report_updates": True,
    }
    assert preferences.view(None)["quiet_hours"] is None
