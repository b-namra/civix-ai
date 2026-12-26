"""What staff see change, as it happens: incidents and official closures.

Read from the append-only ``incident_events`` and ``road_update_events`` tables, so
every route that changes an incident shows up without having to publish anything.
Each poll looks a little back in time (``LOOKBACK``) and skips events it has already
sent, because an event's time is when its transaction started, and a long
transaction can commit an event older than one already sent.

The cursor, which is also the SSE event id, is ``"<microseconds>.<road event id>"``.
The JSON endpoint has no memory of what it sent, so it reads strictly after the
cursor (no look-back); the stream keeps that memory and looks back.
"""

from __future__ import annotations

import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from geoalchemy2.shape import to_shape
from shapely.geometry import box, shape
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.core_models import Ward
from app.domain.models import Incident, IncidentEvent, RoadUpdate, RoadUpdateEvent
from app.domain.report_categories import report_category
from app.security.ward_scope import in_wards

LOOKBACK = timedelta(seconds=30)
BATCH = 200
SEEN = 5000

#: Incident event type -> stream event name. Anything else is ``incident.updated``.
NAMES = {
    "incident_created": "incident.created",
    "merge_review_required": "incident.created",
    "observation_attached": "incident.reported",
    "merged_into": "incident.merged",
    "merge_received": "incident.merged",
    "incident_resolved": "incident.closed",
    "incident_rejected": "incident.closed",
    "human_review": "incident.status",
    "incident_acknowledged": "incident.status",
    "incident_assigned": "incident.status",
    "work_started": "incident.status",
    "incident_reopened": "incident.status",
    "resolution_confirmed": "incident.status",
}
#: Metadata worth passing on; nothing personal.
KEEP = ("target_incident_id", "source_incident_id", "reason_code", "team", "due_at", "outcome")


@dataclass
class Scope:
    municipality_id: uuid.UUID | None
    ward: Ward | None = None
    bbox: tuple[float, float, float, float] | None = None
    #: A staff account's wards: events outside them are never sent.
    ward_ids: frozenset[uuid.UUID] = frozenset()

    def area(self) -> Any:
        if self.ward is not None:
            return to_shape(self.ward.geometry)  # type: ignore[arg-type]
        if self.bbox is not None:
            return box(*self.bbox)
        return None


@dataclass
class Cursor:
    since: datetime
    #: -1 until the first poll: then the last closure event before ``since``.
    road_event_id: int = -1
    seen: OrderedDict[uuid.UUID, None] = field(default_factory=OrderedDict)

    @property
    def token(self) -> str:
        micros = int(self.since.timestamp()) * 1_000_000 + self.since.microsecond
        return f"{micros}.{max(self.road_event_id, 0)}"

    @classmethod
    def parse(cls, token: str | None, now: datetime) -> Cursor:
        if token:
            try:
                micros, road = token.split(".", 1)
                whole, rest = divmod(int(micros), 1_000_000)
                since = datetime.fromtimestamp(whole, tz=UTC).replace(microsecond=rest)
                if since <= now and int(road) >= 0:
                    return cls(since, int(road))
            except ValueError:
                pass
        return cls(now)

    def remember(self, event_id: uuid.UUID) -> None:
        self.seen[event_id] = None
        while len(self.seen) > SEEN:
            self.seen.popitem(last=False)


def _summary(incident: Incident) -> dict[str, Any]:
    stored: Any = incident.location
    point = to_shape(stored) if stored is not None else None
    return {
        "id": str(incident.id),
        "category": incident.canonical_category.value,
        "report_category": report_category(incident.canonical_category),
        "status": incident.status.value,
        "operational_status": incident.operational_status,
        "public_state": incident.public_visibility_status.value,
        "severity": incident.severity_score,
        "priority": incident.priority_score,
        "report_count": incident.observation_count,
        "latitude": point.y if point else None,
        "longitude": point.x if point else None,
        "ward_id": str(incident.ward_id) if incident.ward_id else None,
        "team": incident.assigned_entity,
    }


async def poll(
    session: AsyncSession, scope: Scope, cursor: Cursor, lookback: timedelta = LOOKBACK
) -> list[tuple[str, dict[str, Any]]]:
    """New events since the cursor, oldest first; moves the cursor on."""
    out: list[tuple[datetime, str, dict[str, Any]]] = []
    query = (
        select(IncidentEvent, Incident)
        .join(Incident, Incident.id == IncidentEvent.incident_id)
        .where(IncidentEvent.timestamp > cursor.since - lookback)
        .order_by(IncidentEvent.timestamp, IncidentEvent.id)
        .limit(BATCH + len(cursor.seen))
    )
    if scope.municipality_id is not None:
        query = query.where(Incident.municipality_id == scope.municipality_id)
    if scope.ward_ids:
        query = query.where(in_wards(scope.ward_ids))
    if scope.ward is not None:
        query = query.where(
            (Incident.ward_id == scope.ward.id)
            | (
                Incident.ward_id.is_(None)
                & func.ST_Contains(scope.ward.geometry, Incident.location)
            )
        )
    elif scope.bbox is not None:
        query = query.where(
            func.ST_Intersects(Incident.location, func.ST_MakeEnvelope(*scope.bbox, 4326))
        )
    latest = cursor.since
    for event, incident in (await session.execute(query)).all():
        if event.id in cursor.seen:
            continue
        cursor.remember(event.id)
        latest = max(latest, event.timestamp)
        metadata = event.event_metadata or {}
        out.append(
            (
                event.timestamp,
                NAMES.get(event.event_type, "incident.updated"),
                {
                    "event_id": str(event.id),
                    "type": event.event_type,
                    "at": event.timestamp,
                    "previous_state": event.previous_state,
                    "new_state": event.new_state,
                    "details": {k: metadata[k] for k in KEEP if k in metadata},
                    "incident": _summary(incident),
                },
            )
        )
        if len(out) >= BATCH:
            break

    if cursor.road_event_id < 0:
        cursor.road_event_id = int(
            await session.scalar(
                select(func.coalesce(func.max(RoadUpdateEvent.id), 0)).where(
                    RoadUpdateEvent.at <= cursor.since
                )
            )
            or 0
        )
    road_query = (
        select(RoadUpdateEvent, RoadUpdate)
        .join(RoadUpdate, RoadUpdate.id == RoadUpdateEvent.road_update_id)
        .where(RoadUpdateEvent.id > cursor.road_event_id)
        .order_by(RoadUpdateEvent.id)
        .limit(BATCH)
    )
    if scope.municipality_id is not None:
        road_query = road_query.where(RoadUpdate.municipality_id == scope.municipality_id)
    area = scope.area()
    for road_event, update in (await session.execute(road_query)).all():
        cursor.road_event_id = max(cursor.road_event_id, road_event.id)
        if area is not None:
            try:
                if not shape(update.geometry).intersects(area):
                    continue
            except Exception:  # noqa: BLE001 - a bad shape is not shown in an area
                continue
        out.append(
            (
                road_event.at,
                f"closure.{road_event.action.lower()}",
                {
                    "road_event_id": road_event.id,
                    "action": road_event.action,
                    "at": road_event.at,
                    "road_update": {
                        "id": str(update.id),
                        "kind": update.kind,
                        "cause": update.cause,
                        "road_names": update.road_names,
                        "starts_at": update.starts_at,
                        "expected_end_at": update.expected_end_at,
                        "ended_at": update.ended_at,
                    },
                },
            )
        )
    cursor.since = latest
    out.sort(key=lambda item: item[0])
    return [(name, payload) for _, name, payload in out]
