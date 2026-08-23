"""Application-layer schemas (Pydantic response/transfer models).

These are the API-facing representations of the domain. They intentionally keep
the serialized geometry in a simple, provider-agnostic ``{latitude, longitude}``
shape so clients never need to understand PostGIS ``WKBElement`` internals. No
business logic lives here — only serialization structure.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.domain.enums import (
    IncidentCategory,
    IncidentStatus,
    ObservationDataType,
    ObservationSourceType,
)


class GeoPointModel(BaseModel):
    """Simplified geographic point used in API responses."""

    latitude: float
    longitude: float


class ObservationSchema(BaseModel):
    """Read representation of an :class:`Observation`."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    source_type: ObservationSourceType
    source_provider_id: str | None = None
    data_type: ObservationDataType
    event_category: IncidentCategory | None = None
    location: GeoPointModel | None = None
    observed_at: datetime | None = None
    received_at: datetime | None = None
    media_reference: str | None = None
    description: str | None = None
    model_confidence: float | None = None
    source_confidence: float | None = None
    provenance: dict[str, Any] | None = None
    freshness_metadata: dict[str, Any] | None = None
    created_at: datetime
    incident_id: str | None = None


class IncidentEventSchema(BaseModel):
    """Read representation of an :class:`IncidentEvent`."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    event_type: str
    previous_state: str | None = None
    new_state: str | None = None
    actor: str | None = None
    timestamp: datetime
    metadata: dict[str, Any] | None = None


class IncidentSchema(BaseModel):
    """Read representation of an :class:`Incident`."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    canonical_category: IncidentCategory
    location: GeoPointModel | None = None
    status: IncidentStatus
    severity_score: float | None = None
    impact_score: float | None = None
    priority_score: float | None = None
    confidence: float | None = None
    first_seen_at: datetime | None = None
    last_seen_at: datetime | None = None
    resolved_at: datetime | None = None
    observation_count: int = 0
    assigned_authority: str | None = None
    created_at: datetime
    updated_at: datetime
    events: list[IncidentEventSchema] = Field(default_factory=list)


class CriticalFacilitySchema(BaseModel):
    """Read representation of a persisted PostGIS critical facility."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    osm_id: str
    name: str | None = None
    facility_type: str
    location: GeoPointModel | None = None
    metadata: dict[str, Any] | None = None
    created_at: datetime
    updated_at: datetime


class HealthSchema(BaseModel):
    """Service health response."""

    status: str
    version: str
    database: str


__all__ = [
    "GeoPointModel",
    "ObservationSchema",
    "IncidentEventSchema",
    "IncidentSchema",
    "CriticalFacilitySchema",
    "HealthSchema",
]
