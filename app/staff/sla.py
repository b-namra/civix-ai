"""Service targets: by when a problem should be fixed, and whether it was.

The default hours are starting values chosen for this project, not calibrated
against any municipality's records. A municipality can set its own under
``configuration["sla_hours"]``, for example
``{"garbage": {"high": 12, "medium": 24, "low": 48}}``; the rest keep the defaults.

The due time is the one staff gave when assigning the work, if any; otherwise the
time the problem was first seen plus the target for its category and severity.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from app.domain.enums import IncidentStatus
from app.domain.models import Incident
from app.domain.report_categories import report_category

BANDS = ("high", "medium", "low")

#: Hours to fix, by report category and severity band. Uncalibrated defaults.
DEFAULT_HOURS: dict[str, dict[str, float]] = {
    "road_damage": {"high": 48, "medium": 168, "low": 336},
    "garbage": {"high": 24, "medium": 48, "low": 72},
    "illegal_dumping": {"high": 48, "medium": 96, "low": 168},
    "waterlogging": {"high": 12, "medium": 24, "low": 48},
    "obstruction": {"high": 6, "medium": 24, "low": 48},
    "other": {"high": 72, "medium": 168, "low": 336},
}
#: Hours from first report to a staff decision (verify or reject).
VERIFY_HOURS = 24.0

OPEN = frozenset(
    {
        IncidentStatus.DETECTED,
        IncidentStatus.UNVERIFIED,
        IncidentStatus.VERIFIED,
        IncidentStatus.ACKNOWLEDGED,
        IncidentStatus.ASSIGNED,
        IncidentStatus.IN_PROGRESS,
        IncidentStatus.REOPENED,
    }
)
NEEDS_REVIEW = frozenset({IncidentStatus.DETECTED, IncidentStatus.UNVERIFIED})


def band(severity: float | None) -> str:
    if severity is None:
        return "low"
    if severity >= 0.7:
        return "high"
    if severity >= 0.4:
        return "medium"
    return "low"


def targets(configuration: dict[str, Any] | None) -> dict[str, dict[str, float]]:
    """The defaults with the municipality's own values laid over them."""
    merged = {kind: dict(hours) for kind, hours in DEFAULT_HOURS.items()}
    own = (configuration or {}).get("sla_hours") or {}
    if isinstance(own, dict):
        for kind, hours in own.items():
            if kind in merged and isinstance(hours, dict):
                for name, value in hours.items():
                    if name in BANDS and isinstance(value, int | float) and value > 0:
                        merged[kind][name] = float(value)
    return merged


@dataclass(frozen=True)
class Sla:
    due_at: datetime | None
    target_hours: float | None
    source: str  # ASSIGNMENT, TARGET or NONE
    state: str | None  # ON_TIME, DUE_SOON, OVERDUE, MET, MISSED, or None

    def view(self) -> dict[str, Any]:
        return {
            "due_at": self.due_at,
            "target_hours": self.target_hours,
            "source": self.source,
            "state": self.state,
        }


def evaluate(
    incident: Incident,
    table: dict[str, dict[str, float]],
    now: datetime,
    assigned_due: datetime | None = None,
) -> Sla:
    kind = report_category(incident.canonical_category) or "other"
    hours = table.get(str(kind), table["other"])[band(incident.severity_score)]
    start = incident.first_seen_at or incident.created_at
    if incident.status is IncidentStatus.DISMISSED:
        return Sla(None, hours, "NONE", None)
    if assigned_due is not None:
        due, source = assigned_due, "ASSIGNMENT"
    elif start is not None:
        due, source = start + timedelta(hours=hours), "TARGET"
    else:
        return Sla(None, hours, "NONE", None)
    if incident.status is IncidentStatus.RESOLVED:
        done = incident.resolved_at or now
        return Sla(due, hours, source, "MET" if done <= due else "MISSED")
    if now > due:
        state = "OVERDUE"
    elif due - now <= max(timedelta(hours=2), timedelta(hours=hours) * 0.25):
        state = "DUE_SOON"
    else:
        state = "ON_TIME"
    return Sla(due, hours, source, state)


def parse_due(metadata: dict[str, Any] | None) -> datetime | None:
    value = (metadata or {}).get("due_at")
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None
