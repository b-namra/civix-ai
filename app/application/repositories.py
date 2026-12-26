"""Application-layer repositories.

Thin, async query functions that translate between the domain models and the
API-facing schemas. Keeping these here (rather than in route handlers) ensures
route handlers contain no business or persistence logic, only orchestration.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.geometry import geometry_to_point
from app.application.schemas import (
    IncidentEventSchema,
    IncidentSchema,
    ObservationSchema,
)
from app.domain.models import Incident, Observation
from app.security.ward_scope import in_wards, point_in_wards


async def list_incidents(
    session: AsyncSession,
    *,
    status: str | None = None,
    category: str | None = None,
    limit: int = 100,
    offset: int = 0,
    municipality_id: str | None = None,
    ward_ids: frozenset[uuid.UUID] | None = None,
) -> list[IncidentSchema]:
    """Return a page of incidents, optionally filtered by status/category."""
    stmt = select(Incident).order_by(Incident.updated_at.desc())
    if municipality_id is not None:
        stmt = stmt.where(Incident.municipality_id == municipality_id)
    if ward_ids:
        stmt = stmt.where(in_wards(ward_ids))
    if status is not None:
        stmt = stmt.where(Incident.status == status)
    if category is not None:
        stmt = stmt.where(Incident.canonical_category == category)
    stmt = stmt.limit(limit).offset(offset)
    result = await session.execute(stmt)
    incidents = result.scalars().all()
    return [
        IncidentSchema(
            **_incident_kwargs(incident),
        )
        for incident in incidents
    ]


async def get_incident(
    session: AsyncSession,
    incident_id: str,
    *,
    municipality_id: str | None = None,
    ward_ids: frozenset[uuid.UUID] | None = None,
) -> IncidentSchema | None:
    """Return a single incident (with its event history) or ``None``."""
    stmt = select(Incident).where(Incident.id == incident_id)
    if municipality_id is not None:
        stmt = stmt.where(Incident.municipality_id == municipality_id)
    if ward_ids:
        stmt = stmt.where(in_wards(ward_ids))
    result = await session.execute(stmt)
    incident = result.scalars().first()
    if incident is None:
        return None
    return IncidentSchema(**_incident_kwargs(incident))


async def count_incidents(session: AsyncSession) -> int:
    """Return the total number of incidents."""
    result = await session.execute(select(func.count()).select_from(Incident))
    return int(result.scalar_one())


async def get_observation(
    session: AsyncSession,
    observation_id: str,
    *,
    municipality_id: str | None = None,
    ward_ids: frozenset[uuid.UUID] | None = None,
) -> ObservationSchema | None:
    """Return a single observation or ``None``."""
    stmt = select(Observation).where(Observation.id == observation_id)
    if municipality_id is not None:
        stmt = stmt.where(Observation.municipality_id == municipality_id)
    if ward_ids:
        stmt = stmt.where(
            point_in_wards(ward_ids, Observation.location, Observation.municipality_id)
        )
    result = await session.execute(stmt)
    observation = result.scalars().first()
    if observation is None:
        return None
    return _observation_schema(observation)


async def list_observations(
    session: AsyncSession,
    *,
    source_type: str | None = None,
    category: str | None = None,
    limit: int = 100,
    offset: int = 0,
    municipality_id: str | None = None,
    ward_ids: frozenset[uuid.UUID] | None = None,
) -> list[ObservationSchema]:
    """Return recent observations with optional canonical filters."""
    stmt = select(Observation).order_by(Observation.created_at.desc())
    if municipality_id is not None:
        stmt = stmt.where(Observation.municipality_id == municipality_id)
    if ward_ids:
        stmt = stmt.where(
            point_in_wards(ward_ids, Observation.location, Observation.municipality_id)
        )
    if source_type is not None:
        stmt = stmt.where(Observation.source_type == source_type)
    if category is not None:
        stmt = stmt.where(Observation.event_category == category)
    result = await session.execute(stmt.limit(limit).offset(offset))
    return [_observation_schema(observation) for observation in result.scalars().all()]


def _observation_schema(observation: Observation) -> ObservationSchema:
    return ObservationSchema(
        id=str(observation.id),
        source_type=observation.source_type,
        source_provider_id=observation.source_provider_id,
        data_type=observation.data_type,
        event_category=observation.event_category,
        location=geometry_to_point(observation.location),
        observed_at=observation.observed_at,
        received_at=observation.received_at,
        media_reference=observation.media_reference,
        description=observation.description,
        model_confidence=observation.model_confidence,
        source_confidence=observation.source_confidence,
        provenance=observation.provenance,
        freshness_metadata=observation.freshness_metadata,
        created_at=observation.created_at,
        incident_id=str(observation.incident_id) if observation.incident_id else None,
    )


def _incident_kwargs(incident: Incident) -> dict[str, Any]:
    return {
        "id": str(incident.id),
        "canonical_category": incident.canonical_category,
        "location": geometry_to_point(incident.location),
        "status": incident.status,
        "severity_score": incident.severity_score,
        "impact_score": incident.impact_score,
        "priority_score": incident.priority_score,
        "confidence": incident.confidence,
        "first_seen_at": incident.first_seen_at,
        "last_seen_at": incident.last_seen_at,
        "resolved_at": incident.resolved_at,
        "observation_count": incident.observation_count,
        "assigned_authority": incident.assigned_authority,
        "created_at": incident.created_at,
        "updated_at": incident.updated_at,
        "events": [
            IncidentEventSchema(
                id=str(ev.id),
                event_type=ev.event_type,
                previous_state=ev.previous_state,
                new_state=ev.new_state,
                actor=ev.actor,
                timestamp=ev.timestamp,
                metadata=ev.event_metadata,
            )
            for ev in incident.events
        ],
    }


__all__ = [
    "list_incidents",
    "get_incident",
    "count_incidents",
    "get_observation",
    "list_observations",
]
