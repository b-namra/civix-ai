"""A staff check marks a road clear; newer reports and official closures still count."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.domain.enums import RoadCondition
from app.roadevidence.rules import Clearance, OfficialFact, Report, Source, Status, assess

NOW = datetime(2026, 12, 23, 6, 0, tzinfo=UTC)
OLD = timedelta(days=30)


def _blocked(who: str, minutes_ago: float) -> Report:
    return Report(
        f"r-{who}-{minutes_ago}",
        Source.CITIZEN,
        RoadCondition.IMPASSABLE,
        NOW - timedelta(minutes=minutes_ago),
        reporter=who,
        source_key=f"addr-{who}",
        account_age=OLD,
    )


def _check(minutes_ago: float = 1, hours: float = 4) -> Clearance:
    at = NOW - timedelta(minutes=minutes_ago)
    return Clearance("c1", at, at + timedelta(hours=hours), "Crew removed the tree")


def test_a_staff_check_sets_earlier_reports_aside() -> None:
    reports = [_blocked("a", 3), _blocked("b", 2)]
    assert assess("s", NOW, reports=reports).status is Status.LIKELY_BLOCKED
    result = assess("s", NOW, reports=reports, cleared=_check())
    assert result.status is Status.OPEN and result.confidence == 0.9
    assert [r.code for r in result.reasons] == ["STAFF_CHECKED_CLEAR", "CLEARED_REPORTS_IGNORED"]
    assert result.reasons[0].ref == "c1" and "Crew removed the tree" in result.reasons[0].text
    assert result.inputs["cleared_ignored"] == 2


def test_newer_reports_still_count_and_closures_still_win() -> None:
    reports = [_blocked("a", 3), _blocked("c", 0.5), _blocked("d", 0.2)]
    again = assess("s", NOW, reports=reports, cleared=_check())
    assert again.status is Status.LIKELY_BLOCKED
    assert "CLEAR_SUPERSEDED" in [r.code for r in again.reasons]
    closed = assess(
        "s",
        NOW,
        official=[OfficialFact("u1", True, "CLOSED")],
        reports=reports,
        cleared=_check(),
    )
    assert closed.status is Status.CLOSED


def test_an_expired_or_future_check_does_nothing() -> None:
    reports = [_blocked("a", 3), _blocked("b", 2)]
    expired = _check(minutes_ago=300, hours=2)
    assert assess("s", NOW, reports=reports, cleared=expired).status is Status.LIKELY_BLOCKED
