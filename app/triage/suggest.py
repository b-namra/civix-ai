"""Gather each incident's inputs, apply ``rules.suggest`` and store the result.

The result goes only in the incident's own suggestion fields (``suggested_severity``,
``suggested_priority``, ``suggestion``, ``suggestion_at``). ``severity_score`` and
``priority_score`` belong to staff and are never written here.

When: the alert-free ``civix.suggest_priority`` job scores every open incident that is
new, changed (a report joined, the category or place changed), has a newer photo
check, or was last scored more than ``RESCORE_AFTER`` ago (age counts), and the photo
AI job runs it straight after each batch of photos.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from typing import Any

from geoalchemy2.shape import to_shape
from sqlalchemy import String, and_, cast, func, or_, select, text, union, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from app.domain.core_models import IncidentObservation, ObservationMedia
from app.domain.enums import IncidentStatus
from app.domain.models import Incident, Observation
from app.infrastructure.config import settings
from app.photoai.models import PhotoAssessment
from app.rain.grid import cell_id_for
from app.roadevidence.models import RainCellTotal, RainFeedStatus, RoadStretchRisk
from app.triage import rules

logger = logging.getLogger(__name__)

#: Scores go stale with age, so each open incident is scored again at least this often.
RESCORE_AFTER = timedelta(hours=6)
CLOSED = (IncidentStatus.RESOLVED, IncidentStatus.DISMISSED)
POTHOLE, CRACK = "pothole", "crack"

_ROAD = text(
    """
    SELECT e.highway_class
    FROM routing_edges e
    WHERE ST_DWithin(e.geometry::geography, CAST(:pt AS geography), :near)
    ORDER BY e.geometry <-> CAST(:pt AS geometry)
    LIMIT 1
    """
)
_FACILITY = text(
    """
    SELECT f.name, f.facility_type
    FROM critical_facilities f
    WHERE f.facility_type = ANY(CAST(:types AS text[]))
      AND ST_DWithin(f.geometry::geography, CAST(:pt AS geography), :near)
    ORDER BY ST_Distance(f.geometry::geography, CAST(:pt AS geography))
    LIMIT 1
    """
)


def _box_share(box: Any) -> float:
    try:
        x1, y1, x2, y2 = (float(v) for v in box)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(1.0, (x2 - x1) * (y2 - y1)))


async def _observation_ids(db: AsyncSession, incident_id: uuid.UUID) -> list[uuid.UUID]:
    linked = union(
        select(IncidentObservation.observation_id).where(
            IncidentObservation.incident_id == incident_id
        ),
        select(Observation.id).where(Observation.incident_id == incident_id),
    )
    return list((await db.execute(linked)).scalars().all())


async def gather(db: AsyncSession, incident: Incident, now: datetime) -> rules.Inputs:
    """What is known about ``incident`` now. Unknown parts stay None."""
    ids = await _observation_ids(db, incident.id)
    reporters = (
        (await db.execute(select(Observation.submitting_user_id).where(Observation.id.in_(ids))))
        .scalars()
        .all()
        if ids
        else []
    )
    people = len({r for r in reporters if r is not None})
    without = sum(1 for r in reporters if r is None)

    potholes: int | None = None
    largest: float | None = None
    cracks: int | None = None
    checked = waiting = 0
    if ids:
        rows = (
            (
                await db.execute(
                    select(PhotoAssessment).where(PhotoAssessment.observation_id.in_(ids))
                )
            )
            .scalars()
            .all()
        )
        assessed = [r for r in rows if r.status == "ASSESSED"]
        checked = len(assessed)
        photos = await db.scalar(
            select(func.count())
            .select_from(ObservationMedia)
            .where(ObservationMedia.observation_id.in_(ids))
        )
        waiting = max(0, int(photos or 0) - len(rows))
        if assessed:
            per_photo = []
            largest, cracks = 0.0, 0
            for row in assessed:
                found = row.detections or []
                holes = [d for d in found if str(d.get("class", "")).lower() == POTHOLE]
                per_photo.append(len(holes))
                largest = max([largest, *(_box_share(d.get("box")) for d in holes)])
                cracks += sum(1 for d in found if str(d.get("class", "")).lower() == CRACK)
            potholes = max(per_photo)

    road_class: str | None = None
    near_health = near_school = None
    facilities_loaded = False
    rain: float | None = None
    flood: int | None = None
    point = to_shape(incident.location) if incident.location is not None else None  # type: ignore[arg-type]
    if point is not None:
        pt = f"SRID=4326;POINT({point.x} {point.y})"
        if await db.scalar(text("SELECT EXISTS (SELECT 1 FROM routing_edges)")):
            found_class = await db.scalar(_ROAD, {"pt": pt, "near": rules.ROAD_NEAR_M})
            road_class = (found_class or "").lower()
        facilities_loaded = bool(
            await db.scalar(text("SELECT EXISTS (SELECT 1 FROM critical_facilities)"))
        )
        if facilities_loaded:
            for types, slot in ((rules.HEALTH_TYPES, "health"), (rules.SCHOOL_TYPES, "school")):
                near = (
                    await db.execute(
                        _FACILITY,
                        {"pt": pt, "near": rules.FACILITY_NEAR_M, "types": sorted(types)},
                    )
                ).first()
                if near is not None:
                    name = near.name or str(near.facility_type).capitalize()
                    if slot == "health":
                        near_health = name
                    else:
                        near_school = name
        if incident.canonical_category.value in rules.RAIN_CATEGORIES:
            rain = await _rain(db, point.y, point.x, now)
            flood = await _flood(db, ids)
    seen = incident.first_seen_at or incident.created_at or now
    return rules.Inputs(
        category=incident.canonical_category.value,
        people=people,
        reports_without_account=without,
        age_days=max(0.0, (now - seen).total_seconds() / 86400),
        potholes=potholes,
        largest_pothole_share=largest,
        cracks=cracks,
        photos_checked=checked,
        photos_waiting=waiting,
        road_class=road_class,
        near_health=near_health,
        near_school=near_school,
        facilities_loaded=facilities_loaded,
        rain_mm_24h=rain,
        flood_prone_percentile=flood,
    )


async def _rain(db: AsyncSession, lat: float, lon: float, now: datetime) -> float | None:
    """24-hour rain in the grid cell, or None when the feed is down or stale."""
    status = await db.get(RainFeedStatus, 1)
    fresh = timedelta(minutes=settings.rain_feed_max_age_minutes)
    if status is None or not status.ok or status.last_success_at is None:
        return None
    if now - status.last_success_at > fresh:
        return None
    cell = cell_id_for(lat, lon)
    row = await db.get(RainCellTotal, cell) if cell else None
    return None if row is None else float(row.mm_long)


async def _flood(db: AsyncSession, observation_ids: list[uuid.UUID]) -> int | None:
    """The highest flood-prone percentile among the reports' road stretches, if ranked."""
    if not observation_ids:
        return None
    stretches = [
        s
        for s in (
            await db.execute(
                select(Observation.road_stretch_id).where(Observation.id.in_(observation_ids))
            )
        ).scalars()
        if s
    ]
    if not stretches:
        return None
    newest = (
        select(RoadStretchRisk)
        .where(RoadStretchRisk.road_stretch_id.in_(sorted(set(stretches))))
        .distinct(RoadStretchRisk.road_stretch_id)
        .order_by(RoadStretchRisk.road_stretch_id, RoadStretchRisk.assessed_at.desc())
    )
    ranked = [r for r in (await db.execute(newest)).scalars() if r.assessed]
    if not ranked:
        return None
    return round(100 * max(min(1.0, max(0.0, r.risk)) for r in ranked))


async def score(db: AsyncSession, incident: Incident, now: datetime) -> dict[str, Any]:
    """Score one incident and store it in its suggestion fields. The caller commits."""
    inputs = await gather(db, incident, now)
    found = rules.suggest(inputs)
    found["computed_at"] = now.isoformat()
    # What it was worked out from, so a change to any of these marks it stale.
    found["scored_with"] = {
        "reports": incident.observation_count,
        "category": incident.canonical_category.value,
    }
    values = {
        "suggestion": found,
        "suggestion_at": now,
        "suggested_severity": found["severity"]["value"] if found["severity"] else None,
        "suggested_priority": found["priority"]["value"] if found["priority"] else None,
    }
    # A plain UPDATE that keeps updated_at: scoring is not a change to the incident, and
    # a moved updated_at would mark it stale again at once.
    await db.execute(
        update(Incident)
        .where(Incident.id == incident.id)
        .values(**values, updated_at=Incident.updated_at)
        .execution_options(synchronize_session=False)
    )
    for name, value in values.items():
        set_committed_value(incident, name, value)
    return found


def stale(now: datetime) -> Any:
    """SQL: open incidents whose suggestion is missing or out of date."""
    newer_photo = (
        select(PhotoAssessment.observation_id)
        .join(Observation, Observation.id == PhotoAssessment.observation_id)
        .where(
            Observation.incident_id == Incident.id,
            PhotoAssessment.assessed_at > Incident.suggestion_at,
        )
        .exists()
    )
    return and_(
        Incident.status.not_in(CLOSED),
        or_(
            Incident.suggestion_at.is_(None),
            Incident.suggestion["rules_version"].astext != rules.RULES_VERSION,
            Incident.updated_at > Incident.suggestion_at,
            Incident.suggestion["scored_with"]["reports"].astext
            != cast(Incident.observation_count, String),
            Incident.suggestion["scored_with"]["category"].astext
            != cast(Incident.canonical_category, String),
            Incident.suggestion_at < now - RESCORE_AFTER,
            newer_photo,
        ),
    )


async def refresh(db: AsyncSession, now: datetime | None = None, *, limit: int = 200) -> int:
    """Score the stale open incidents (most stale first). Commits. Returns how many."""
    now = now or datetime.now(UTC)
    rows = (
        await db.scalars(
            select(Incident)
            .where(stale(now))
            .order_by(Incident.suggestion_at.asc().nullsfirst())
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
    ).all()
    for incident in rows:
        try:
            async with db.begin_nested():
                await score(db, incident, now)
        except Exception:
            logger.warning("Suggested priority not worked out for %s", incident.id, exc_info=True)
    await db.commit()
    return len(rows)


async def refresh_ids(
    db: AsyncSession, incident_ids: Iterable[uuid.UUID], now: datetime | None = None
) -> int:
    """Score these incidents now (closed ones are skipped). Commits."""
    now = now or datetime.now(UTC)
    wanted = sorted(set(incident_ids))
    if not wanted:
        return 0
    rows = (
        await db.scalars(
            select(Incident).where(Incident.id.in_(wanted), Incident.status.not_in(CLOSED))
        )
    ).all()
    for incident in rows:
        await score(db, incident, now)
    await db.commit()
    return len(rows)


async def refresh_with(factory: Callable[[], Any], now: datetime | None = None) -> int:
    async with factory() as db:
        return await refresh(db, now)


# ------------------------------------------------------------------ how staff see it


def staff_view(incident: Incident) -> dict[str, Any]:
    """Severity and priority as staff see them: their own value first, else the rules'.

    ``source`` is ``STAFF`` (a value staff set; the rules never change it),
    ``SUGGESTED_BY_RULES``, or ``NOT_SCORED``."""
    found = incident.suggestion or None

    def one(staff: float | None, part: str) -> dict[str, Any]:
        suggested = (found or {}).get(part)
        if staff is not None:
            return {"value": staff, "source": "STAFF"}
        if suggested:
            return {"value": suggested["value"], "source": "SUGGESTED_BY_RULES"}
        return {"value": None, "source": "NOT_SCORED"}

    severity = one(incident.severity_score, "severity")
    if severity["value"] is not None:
        severity["band"] = rules.band(round(100 * severity["value"]))
    return {
        "severity": severity,
        "priority": one(incident.priority_score, "priority"),
        "suggestion": found
        or {
            "status": "NOT_SCORED",
            "label": "Not scored yet",
            "basis": "SUGGESTED_BY_RULES",
            "rules_version": rules.RULES_VERSION,
            "why_not": "Not worked out yet; the rules run within a minute of a change",
            "severity": None,
            "priority": None,
            "missing": [],
            "computed_at": None,
        },
    }


def queue_priority(incident: Incident) -> float | None:
    """What the queue sorts by: the staff priority, else the suggested one."""
    if incident.priority_score is not None:
        return incident.priority_score
    return incident.suggested_priority


def queue_severity(incident: Incident) -> float | None:
    if incident.severity_score is not None:
        return incident.severity_score
    return incident.suggested_severity


__all__ = [
    "RESCORE_AFTER",
    "gather",
    "queue_priority",
    "queue_severity",
    "refresh",
    "refresh_ids",
    "refresh_with",
    "score",
    "staff_view",
    "stale",
]
