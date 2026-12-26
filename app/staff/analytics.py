"""Figures for the official dashboard's analytics page, from stored records only.

Counts are of incidents (one problem however many people reported it), merged
incidents left out. Days and weeks are Kathmandu days and weeks (weeks start on
Sunday). Road figures cover the whole map, because road reports are not tied to a
municipality.
"""

from __future__ import annotations

import math
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.boundaries.incident_wards import wards_of
from app.domain.core_models import Municipality
from app.domain.enums import IncidentStatus
from app.domain.models import Incident, IncidentEvent
from app.domain.report_categories import report_category
from app.roadevidence.models import RoadAssessmentRow, RoadEvidenceItem
from app.staff import sla

KATHMANDU = ZoneInfo("Asia/Kathmandu")
FLAGGED = ("CLOSED", "LIKELY_BLOCKED", "CAUTION")
CATEGORIES = ("road_damage", "garbage", "illegal_dumping", "waterlogging", "obstruction", "other")


@dataclass(frozen=True)
class Window:
    start: datetime
    end: datetime
    bucket: str  # day or week

    def key(self, at: datetime) -> date:
        day = at.astimezone(KATHMANDU).date()
        if self.bucket == "week":
            return day - timedelta(days=(day.weekday() + 1) % 7)
        return day

    def periods(self) -> list[date]:
        found, day = [], self.key(self.start)
        last = self.key(self.end)
        step = timedelta(days=7 if self.bucket == "week" else 1)
        while day <= last:
            found.append(day)
            day += step
        return found

    def holds(self, at: datetime | None) -> bool:
        return at is not None and self.start <= at < self.end


def percentile(values: list[float], share: float) -> float | None:
    """Nearest-rank percentile, rounded to 0.1."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(share * len(ordered)))
    return round(ordered[rank - 1], 1)


def _hours(incident: Incident) -> float | None:
    start = incident.first_seen_at or incident.created_at
    if incident.resolved_at is None or start is None:
        return None
    return max(0.0, (incident.resolved_at - start).total_seconds() / 3600)


async def _incidents(
    db: AsyncSession, municipality_id: uuid.UUID | None, window: Window, kinds: set[str] | None
) -> list[Incident]:
    query = select(Incident).where(
        or_(Incident.operational_status.is_(None), Incident.operational_status != "MERGED"),
        or_(
            Incident.created_at.between(window.start, window.end),
            Incident.resolved_at.between(window.start, window.end),
            Incident.status.in_(sorted(sla.OPEN)),
        ),
    )
    if municipality_id is not None:
        query = query.where(Incident.municipality_id == municipality_id)
    rows = list((await db.scalars(query)).all())
    if kinds:
        rows = [r for r in rows if str(report_category(r.canonical_category) or "other") in kinds]
    return rows


async def _assigned_due(db: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, datetime]:
    if not ids:
        return {}
    rows = await db.execute(
        select(IncidentEvent.incident_id, IncidentEvent.event_metadata)
        .where(IncidentEvent.incident_id.in_(ids), IncidentEvent.event_type == "incident_assigned")
        .distinct(IncidentEvent.incident_id)
        .order_by(IncidentEvent.incident_id, IncidentEvent.timestamp.desc())
    )
    return {
        incident_id: due
        for incident_id, metadata in rows.all()
        if (due := sla.parse_due(metadata)) is not None
    }


async def _roads(db: AsyncSession, window: Window, top: int) -> dict[str, list[dict[str, Any]]]:
    reported = await db.execute(
        select(
            RoadEvidenceItem.road_stretch_id,
            func.count(),
            func.count(func.distinct(RoadEvidenceItem.reporter_user_id)),
        )
        .where(
            RoadEvidenceItem.kind == "CITIZEN_REPORT",
            RoadEvidenceItem.observed_at >= window.start,
            RoadEvidenceItem.observed_at < window.end,
        )
        .group_by(RoadEvidenceItem.road_stretch_id)
        .order_by(func.count().desc(), RoadEvidenceItem.road_stretch_id)
        .limit(top)
    )
    by_reports = [
        {"road_stretch_id": stretch, "reports": int(n), "signed_in_reporters": int(people)}
        for stretch, n, people in reported.all()
    ]
    # Hours each stretch spent flagged within the window, from its verdict history.
    rows = (
        await db.execute(
            select(
                RoadAssessmentRow.road_stretch_id,
                RoadAssessmentRow.status,
                RoadAssessmentRow.computed_at,
            )
            .where(RoadAssessmentRow.computed_at < window.end)
            .where(
                RoadAssessmentRow.road_stretch_id.in_(
                    select(RoadAssessmentRow.road_stretch_id)
                    .where(
                        RoadAssessmentRow.computed_at >= window.start - timedelta(days=7),
                        RoadAssessmentRow.computed_at < window.end,
                        RoadAssessmentRow.status.in_(FLAGGED),
                    )
                    .distinct()
                )
            )
            .order_by(RoadAssessmentRow.road_stretch_id, RoadAssessmentRow.computed_at)
        )
    ).all()
    hours: dict[str, float] = defaultdict(float)
    worst: dict[str, str] = {}
    history: dict[str, list[tuple[str, datetime]]] = defaultdict(list)
    for stretch, status, at in rows:
        history[stretch].append((status, at))
    rank = {"CLOSED": 3, "LIKELY_BLOCKED": 2, "CAUTION": 1}
    for stretch, steps in history.items():
        for index, (status, at) in enumerate(steps):
            until = steps[index + 1][1] if index + 1 < len(steps) else window.end
            start, stop = max(at, window.start), min(until, window.end)
            if status in FLAGGED and stop > start:
                hours[stretch] += (stop - start).total_seconds() / 3600
                if rank[status] > rank.get(worst.get(stretch, ""), 0):
                    worst[stretch] = status
    by_hours = [
        {"road_stretch_id": s, "hours_flagged": round(h, 1), "worst_status": worst.get(s)}
        for s, h in sorted(hours.items(), key=lambda item: (-item[1], item[0]))[:top]
        if h > 0
    ]
    return {"by_reports": by_reports, "by_hours_flagged": by_hours}


async def build(
    db: AsyncSession,
    *,
    municipality_id: uuid.UUID | None,
    window: Window,
    now: datetime,
    kinds: set[str] | None = None,
    ward_ids: frozenset[uuid.UUID] | None = None,
    top_roads: int = 10,
) -> dict[str, Any]:
    """``ward_ids`` keeps only incidents in those wards (a named ward, or a staff
    account's wards); each incident's ward is the saved one or the one it lies in."""
    rows = await _incidents(db, municipality_id, window, kinds)
    placed = await wards_of(db, (r.id for r in rows))
    if ward_ids:
        rows = [r for r in rows if r.id in placed and placed[r.id].id in ward_ids]
    tables: dict[uuid.UUID, dict[str, dict[str, float]]] = {}
    configs = await db.execute(
        select(Municipality.id, Municipality.configuration).where(
            Municipality.id.in_({r.municipality_id for r in rows if r.municipality_id})
        )
    )
    tables = {mid: sla.targets(config) for mid, config in configs.all()}
    due = await _assigned_due(db, [r.id for r in rows])
    default = sla.targets(None)

    def blank() -> dict[str, Any]:
        return {"reported": 0, "resolved": 0, "dismissed": 0, "open": 0, "overdue_now": 0}

    by_category: dict[str, dict[str, Any]] = {kind: blank() for kind in CATEGORIES}
    by_ward: dict[str, dict[str, Any]] = {}
    times = {key: {"reported": 0, "resolved": 0} for key in window.periods()}
    fix_hours: dict[str, list[float]] = defaultdict(list)
    met: dict[str, dict[str, int]] = {kind: {"met": 0, "missed": 0} for kind in CATEGORIES}
    for row in rows:
        kind = str(report_category(row.canonical_category) or "other")
        ward = placed.get(row.id)
        ward_key = ward.code if ward else "unplaced"
        if ward_key not in by_ward:
            by_ward[ward_key] = {**blank(), "ward": ward.name if ward else None}
        state = sla.evaluate(
            row,
            tables.get(row.municipality_id, default) if row.municipality_id else default,
            now,
            due.get(row.id),
        )
        for bucket in (by_category[kind], by_ward[ward_key]):
            if window.holds(row.created_at):
                bucket["reported"] += 1
                if row.status is IncidentStatus.DISMISSED:
                    bucket["dismissed"] += 1
            if row.status is IncidentStatus.RESOLVED and window.holds(row.resolved_at):
                bucket["resolved"] += 1
            if row.status in sla.OPEN:
                bucket["open"] += 1
                if state.state == "OVERDUE":
                    bucket["overdue_now"] += 1
        if window.holds(row.created_at):
            times[window.key(row.created_at)]["reported"] += 1
        if row.status is IncidentStatus.RESOLVED and window.holds(row.resolved_at):
            assert row.resolved_at is not None
            times[window.key(row.resolved_at)]["resolved"] += 1
            hours = _hours(row)
            if hours is not None:
                fix_hours[kind].append(hours)
            if state.state in ("MET", "MISSED"):
                met[kind]["met" if state.state == "MET" else "missed"] += 1
    resolution = [
        {
            "report_category": kind,
            "resolved": len(fix_hours[kind]),
            "median_hours": percentile(fix_hours[kind], 0.5),
            "p90_hours": percentile(fix_hours[kind], 0.9),
            "mean_hours": round(sum(fix_hours[kind]) / len(fix_hours[kind]), 1)
            if fix_hours[kind]
            else None,
        }
        for kind in CATEGORIES
    ]
    every = [h for values in fix_hours.values() for h in values]
    total_met = sum(v["met"] for v in met.values())
    total_missed = sum(v["missed"] for v in met.values())
    return {
        "window": {
            "from": window.start,
            "to": window.end,
            "bucket": window.bucket,
            "time_zone": "Asia/Kathmandu",
        },
        "summary": {
            "reported": sum(c["reported"] for c in by_category.values()),
            "resolved": sum(c["resolved"] for c in by_category.values()),
            "dismissed": sum(c["dismissed"] for c in by_category.values()),
            "open_now": sum(c["open"] for c in by_category.values()),
            "overdue_now": sum(c["overdue_now"] for c in by_category.values()),
            "median_hours_to_resolve": percentile(every, 0.5),
            "sla_met": total_met,
            "sla_missed": total_missed,
            "sla_met_share": round(total_met / (total_met + total_missed), 3)
            if total_met + total_missed
            else None,
        },
        "by_category": [{"report_category": k, **v} for k, v in by_category.items()],
        "by_ward": [{"ward_code": k, **v} for k, v in sorted(by_ward.items())],
        "over_time": [{"period": k.isoformat(), **v} for k, v in times.items()],
        "resolution": resolution,
        "sla": [{"report_category": k, **v} for k, v in met.items()],
        "worst_roads": await _roads(db, window, top_roads),
        "sla_note": "Service targets are starting values, not calibrated.",
    }


#: CSV sections: name -> (path into the result, columns).
CSV_SECTIONS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "by_category": (
        ("by_category",),
        ("report_category", "reported", "resolved", "dismissed", "open", "overdue_now"),
    ),
    "by_ward": (
        ("by_ward",),
        ("ward_code", "ward", "reported", "resolved", "dismissed", "open", "overdue_now"),
    ),
    "over_time": (("over_time",), ("period", "reported", "resolved")),
    "resolution": (
        ("resolution",),
        ("report_category", "resolved", "median_hours", "p90_hours", "mean_hours"),
    ),
    "sla": (("sla",), ("report_category", "met", "missed")),
    "worst_roads_reports": (
        ("worst_roads", "by_reports"),
        ("road_stretch_id", "reports", "signed_in_reporters"),
    ),
    "worst_roads_hours": (
        ("worst_roads", "by_hours_flagged"),
        ("road_stretch_id", "hours_flagged", "worst_status"),
    ),
}
