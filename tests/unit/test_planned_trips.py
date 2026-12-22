"""Planned trips: when their alert window is open, and the alert text."""

from __future__ import annotations

from datetime import UTC, datetime

from app.alerts import templates
from app.alerts.planned import departure_in_window

# Kathmandu is UTC+05:45. 2026-12-21 is a Monday.
PLAN = {"departs_at": "08:15", "days": [0, 1, 2, 3, 4], "before_minutes": 60, "after_minutes": 30}


def _at(text: str) -> datetime:
    return datetime.fromisoformat(text)


def test_the_window_opens_before_the_departure_and_closes_after_it() -> None:
    assert departure_in_window(PLAN, _at("2026-12-21T07:14:00+05:45")) is None
    departs = departure_in_window(PLAN, _at("2026-12-21T07:15:00+05:45"))
    assert departs is not None and departs.isoformat() == "2026-12-21T08:15:00+05:45"
    assert departure_in_window(PLAN, _at("2026-12-21T08:45:00+05:45")) == departs
    assert departure_in_window(PLAN, _at("2026-12-21T08:46:00+05:45")) is None
    # The same moment in UTC.
    assert departure_in_window(PLAN, datetime(2026, 12, 21, 2, 0, tzinfo=UTC)) == departs


def test_only_on_the_listed_weekdays() -> None:
    assert departure_in_window(PLAN, _at("2026-12-26T08:00:00+05:45")) is None  # Saturday
    every_day = PLAN | {"days": []}
    assert departure_in_window(every_day, _at("2026-12-26T08:00:00+05:45")) is not None


def test_a_window_can_cross_midnight() -> None:
    late = {"departs_at": "00:20", "before_minutes": 60, "after_minutes": 10}
    departs = departure_in_window(late, _at("2026-12-21T23:30:00+05:45"))
    assert departs is not None and departs.isoformat() == "2026-12-22T00:20:00+05:45"


def test_the_alert_says_how_much_longer_the_way_around_takes_in_both_languages() -> None:
    text = templates.planned_trip(
        "CLOSED",
        name="Office",
        roads=["Main Road"],
        departs_local="08:15",
        delay_minutes=7,
        no_route=False,
    )
    assert text.title_en == "Road closed: Main Road"
    assert "Officials have closed a road on your trip “Office”" in text.body_en
    assert "Your usual departure is 08:15." in text.body_en
    assert "about 7 min longer" in text.body_en
    assert "०८:१५" in text.body_ne and "७ मिनेट" in text.body_ne

    reported = templates.planned_trip(
        "LIKELY_BLOCKED",
        name="Office",
        roads=[],
        departs_local="08:15",
        delay_minutes=None,
        no_route=True,
    )
    assert "not an official closure" in reported.body_en
    assert "No other route was found right now." in reported.body_en
