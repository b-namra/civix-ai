"""Dates must format the same on Windows, macOS and Linux."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from pathlib import Path

from app.application.dates import clock_12h, day_month_year

ROOT = Path(__file__).resolve().parents[2]
#: strftime directives that exist only on some systems (Windows rejects most of
#: them, and Python raises ValueError there): no-padding flags, %e, %k, %l, %P, %s.
NOT_PORTABLE = re.compile(r"%[-#_^0]?[-#][a-zA-Z]|%[eklPs](?![a-zA-Z_])")
FORMAT_CALL = re.compile(r"strftime\(\s*([rbuf]*)(['\"])(.*?)\2")


def test_day_month_year_has_no_leading_zero() -> None:
    assert day_month_year(date(2026, 12, 5)) == "5 Dec 2026"
    assert day_month_year(datetime(2027, 1, 23, 22, 0, tzinfo=UTC)) == "23 Jan 2027"


def test_twelve_hour_clock() -> None:
    assert clock_12h(datetime(2026, 12, 5, 0, 7)) == "12:07 AM"
    assert clock_12h(datetime(2026, 12, 5, 7, 5)) == "7:05 AM"
    assert clock_12h(datetime(2026, 12, 5, 12, 0)) == "12:00 PM"
    assert clock_12h(datetime(2026, 12, 5, 19, 30)) == "7:30 PM"


def test_no_platform_specific_strftime_in_the_code() -> None:
    found = []
    for folder in ("app", "scripts"):
        for path in (ROOT / folder).rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            for match in FORMAT_CALL.finditer(text):
                if NOT_PORTABLE.search(match.group(3)):
                    line = text[: match.start()].count("\n") + 1
                    found.append(f"{path.relative_to(ROOT)}:{line}: {match.group(3)}")
    assert found == [], "Use app.application.dates instead of: " + ", ".join(found)


def test_the_guard_catches_the_linux_only_flags() -> None:
    for bad in ("%-d %b %Y", "%#d", "%e", "%l:%M", "%-I:%M"):
        assert NOT_PORTABLE.search(bad), bad
    for good in ("%Y-%m-%dT%H:%M:%SZ", "%H:%M", "%d %b %Y", "%I:%M %p"):
        assert not NOT_PORTABLE.search(good), good
