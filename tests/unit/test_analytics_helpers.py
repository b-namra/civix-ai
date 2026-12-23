"""Percentiles and Kathmandu days and weeks for analytics."""

from __future__ import annotations

from datetime import UTC, date, datetime

from app.staff.analytics import Window, percentile


def test_nearest_rank_percentiles() -> None:
    assert percentile([], 0.5) is None
    assert percentile([5.0], 0.9) == 5.0
    assert percentile([1, 2, 3, 4, 10], 0.5) == 3.0
    assert percentile([1, 2, 3, 4, 10], 0.9) == 10.0


def test_days_and_weeks_are_kathmandu_ones() -> None:
    # 18:30 UTC on the 22nd is 00:15 on the 23rd in Kathmandu.
    late = datetime(2026, 12, 22, 18, 30, tzinfo=UTC)
    days = Window(datetime(2026, 12, 20, tzinfo=UTC), datetime(2026, 12, 23, 6, tzinfo=UTC), "day")
    assert days.key(late) == date(2026, 12, 23)
    assert days.periods()[0] == date(2026, 12, 20) and days.periods()[-1] == date(2026, 12, 23)
    weeks = Window(datetime(2026, 12, 1, tzinfo=UTC), datetime(2026, 12, 23, tzinfo=UTC), "week")
    assert weeks.key(late) == date(2026, 12, 20)  # the Sunday before
    assert all(p.weekday() == 6 for p in weeks.periods())
