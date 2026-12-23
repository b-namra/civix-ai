"""The staff stream's cursor survives a reconnect exactly."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.staff.events import Cursor

NOW = datetime(2026, 12, 23, 6, 0, 0, 123456, tzinfo=UTC)


def test_the_cursor_round_trips_to_the_microsecond() -> None:
    cursor = Cursor(NOW - timedelta(minutes=5), 42)
    again = Cursor.parse(cursor.token, NOW)
    assert (again.since, again.road_event_id) == (cursor.since, 42)


def test_a_bad_or_future_cursor_starts_from_now() -> None:
    for token in (
        None,
        "",
        "nonsense",
        "1.-5",
        f"{int((NOW + timedelta(days=1)).timestamp() * 1e6)}.1",
    ):
        fresh = Cursor.parse(token, NOW)
        assert fresh.since == NOW and fresh.road_event_id == -1
