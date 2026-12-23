"""Dates written for people, the same on every operating system.

``strftime`` flags such as ``%-d`` (no leading zero) exist only on Linux and macOS,
and ``%b`` follows the computer's language setting. These helpers build the text
from the date's own numbers instead.
"""

from __future__ import annotations

from datetime import date, datetime

MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def day_month_year(value: date | datetime) -> str:
    """``5 Dec 2026``: the day without a leading zero, an English month, the year."""
    return f"{value.day} {MONTHS[value.month - 1]} {value.year}"


def clock_12h(value: datetime) -> str:
    """``7:05 AM``: a 12-hour clock without a leading zero, in English."""
    hour = value.hour % 12 or 12
    return f"{hour}:{value.minute:02d} {'AM' if value.hour < 12 else 'PM'}"
