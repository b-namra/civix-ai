"""Service targets: due times, states, and a municipality's own hours."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.domain.enums import IncidentCategory, IncidentStatus
from app.domain.models import Incident
from app.staff import sla

NOW = datetime(2026, 12, 23, 6, 0, tzinfo=UTC)


def _incident(
    category: IncidentCategory, severity: float | None, hours_ago: float, **kw: object
) -> Incident:
    return Incident(
        canonical_category=category,
        severity_score=severity,
        first_seen_at=NOW - timedelta(hours=hours_ago),
        status=kw.pop("status", IncidentStatus.VERIFIED),
        **kw,
    )


def test_bands_and_defaults() -> None:
    assert (sla.band(0.9), sla.band(0.5), sla.band(0.1), sla.band(None)) == (
        "high",
        "medium",
        "low",
        "low",
    )
    table = sla.targets(None)
    garbage = sla.evaluate(_incident(IncidentCategory.GARBAGE, 0.8, 30), table, NOW)
    assert (garbage.target_hours, garbage.source, garbage.state) == (24, "TARGET", "OVERDUE")
    pothole = sla.evaluate(_incident(IncidentCategory.POTHOLE, 0.5, 1), table, NOW)
    assert pothole.state == "ON_TIME" and pothole.due_at == NOW + timedelta(hours=167)
    soon = sla.evaluate(_incident(IncidentCategory.GARBAGE, 0.8, 20), table, NOW)
    assert soon.state == "DUE_SOON"  # 4 h left of 24


def test_assignment_due_wins_and_closed_incidents() -> None:
    table = sla.targets(None)
    row = _incident(IncidentCategory.GARBAGE, 0.8, 30)
    later = NOW + timedelta(hours=5)
    assert sla.evaluate(row, table, NOW, later).state in {"ON_TIME", "DUE_SOON"}
    assert sla.evaluate(row, table, NOW, later).source == "ASSIGNMENT"
    done = _incident(IncidentCategory.GARBAGE, 0.8, 30, status=IncidentStatus.RESOLVED)
    done.resolved_at = NOW - timedelta(hours=20)  # 10 h after the report
    assert sla.evaluate(done, table, NOW).state == "MET"
    done.resolved_at = NOW
    assert sla.evaluate(done, table, NOW).state == "MISSED"
    gone = _incident(IncidentCategory.GARBAGE, 0.8, 30, status=IncidentStatus.DISMISSED)
    assert sla.evaluate(gone, table, NOW).state is None


def test_a_municipality_can_set_its_own_hours() -> None:
    table = sla.targets(
        {"sla_hours": {"garbage": {"high": 48, "bogus": 1}, "volcano": {"high": 1}}}
    )
    assert table["garbage"] == {"high": 48.0, "medium": 48, "low": 72}
    assert "volcano" not in table
    assert sla.evaluate(_incident(IncidentCategory.GARBAGE, 0.8, 30), table, NOW).state == "ON_TIME"
    assert sla.parse_due({"due_at": "2026-12-24T10:00:00+05:45"}) is not None
    assert sla.parse_due({"due_at": "soon"}) is None
