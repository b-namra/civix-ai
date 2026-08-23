"""SQLAlchemy ORM models for the Civix AI core domain (Phase 0A).

These models define the persistent shape of the platform. They deliberately:

* live in the ``domain`` layer and depend only on :mod:`app.domain.base`,
  :mod:`app.domain.enums` and ``geoalchemy2``/``sqlalchemy``;
* use PostGIS ``Geometry(Point, srid=4326)`` for every spatial attribute;
* use ``JSONB`` for every semi-structured attribute;
* use timezone-aware UTC ``DateTime`` columns everywhere;
* contain **no** provider-specific fields — those live in the normalized
  snapshot entities (:class:`WeatherSnapshot`, :class:`HydrologySnapshot`,
  :class:`HazardObservation`) which reference a generic ``provider`` string.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from geoalchemy2 import Geometry
from sqlalchemy import (
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.domain.base import Base
from app.domain.enums import (
    IncidentCategory,
    IncidentStatus,
    ObservationDataType,
    ObservationSourceType,
)

SRID_WGS84 = 4326


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


class Observation(Base):
    """A single raw signal about the urban environment.

    Observations are the lowest-level, append-only facts produced by sources
    (citizens, officers, cameras, sensors, government/weather/hydrology APIs).
    They are intentionally immutable once stored (apart from linkage to an
    incident) and never carry provider secrets.
    """

    __tablename__ = "observations"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    source_type: Mapped[ObservationSourceType] = mapped_column(nullable=False)
    source_provider_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    data_type: Mapped[ObservationDataType] = mapped_column(nullable=False)
    event_category: Mapped[IncidentCategory | None] = mapped_column(nullable=True)
    location: Mapped[object | None] = mapped_column(
        Geometry("POINT", srid=SRID_WGS84), nullable=True
    )
    observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    media_reference: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    model_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    source_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    provenance: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    freshness_metadata: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    incident_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("incidents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    incident: Mapped[Incident | None] = relationship(
        "Incident", back_populates="observations", foreign_keys=[incident_id]
    )

    __table_args__ = (
        Index("ix_observations_location", "location", postgresql_using="gist"),
    )


class Incident(Base):
    """A deduplicated, canonical real-world civic event.

    An incident aggregates one or more :class:`Observation` records that refer
    to the same underlying real-world situation. Its lifecycle is captured by an
    append-only list of :class:`IncidentEvent` rows.
    """

    __tablename__ = "incidents"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    canonical_category: Mapped[IncidentCategory] = mapped_column(nullable=False, index=True)
    location: Mapped[object | None] = mapped_column(
        Geometry("POINT", srid=SRID_WGS84), nullable=True
    )
    status: Mapped[IncidentStatus] = mapped_column(
        nullable=False, default=IncidentStatus.DETECTED, index=True
    )
    severity_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    impact_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    priority_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    first_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    observation_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    assigned_authority: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    observations: Mapped[list[Observation]] = relationship(
        "Observation",
        back_populates="incident",
        foreign_keys="Observation.incident_id",
        cascade="save-update, merge",
        lazy="selectin",
    )
    events: Mapped[list[IncidentEvent]] = relationship(
        "IncidentEvent",
        back_populates="incident",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="IncidentEvent.timestamp",
    )

    __table_args__ = (
        Index("ix_incidents_location", "location", postgresql_using="gist"),
    )


class IncidentEvent(Base):
    """Append-only lifecycle event for an :class:`Incident`.

    Every status transition or significant state mutation is recorded here so
    the incident history remains auditable and replayable.
    """

    __tablename__ = "incident_events"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    previous_state: Mapped[str | None] = mapped_column(String(64), nullable=True)
    new_state: Mapped[str | None] = mapped_column(String(64), nullable=True)
    actor: Mapped[str | None] = mapped_column(String(255), nullable=True)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )
    event_metadata: Mapped[dict[str, Any] | None] = mapped_column("metadata", JSONB, nullable=True)

    incident: Mapped[Incident] = relationship("Incident", back_populates="events")


class UrbanState(Base):
    """Derived, point-in-time view of an urban entity's condition.

    An urban entity (e.g. a road segment, intersection or facility) has a
    computed accessibility/disruption/hazard state that is refreshed as new
    observations, incidents and external snapshots arrive.
    """

    __tablename__ = "urban_states"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    entity_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    location: Mapped[object | None] = mapped_column(
        Geometry("POINT", srid=SRID_WGS84), nullable=True
    )
    accessibility_state: Mapped[str | None] = mapped_column(String(64), nullable=True)
    active_incident_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    disruption_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    hazard_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_updated: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    source_freshness: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    __table_args__ = (
        Index("ix_urban_states_location", "location", postgresql_using="gist"),
    )


class WeatherSnapshot(Base):
    """Normalized, point-in-time weather observation/forecast snapshot."""

    __tablename__ = "weather_snapshots"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    provider: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    upstream_source: Mapped[str | None] = mapped_column(String(255), nullable=True)
    observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    generated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    location: Mapped[object | None] = mapped_column(
        Geometry("POINT", srid=SRID_WGS84), nullable=True
    )
    forecast_horizon_hours: Mapped[int | None] = mapped_column(Integer, nullable=True)
    values: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    units: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    raw_payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    freshness: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        Index("ix_weather_snapshots_location", "location", postgresql_using="gist"),
    )


class HydrologySnapshot(Base):
    """Normalized hydrology station reading (e.g. river/water level)."""

    __tablename__ = "hydrology_snapshots"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    provider: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    upstream_source: Mapped[str | None] = mapped_column(String(255), nullable=True)
    observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    station_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    station_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    location: Mapped[object | None] = mapped_column(
        Geometry("POINT", srid=SRID_WGS84), nullable=True
    )
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    unit: Mapped[str | None] = mapped_column(String(64), nullable=True)
    parameter: Mapped[str | None] = mapped_column(String(128), nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    raw_payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    freshness: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        Index("ix_hydrology_snapshots_location", "location", postgresql_using="gist"),
    )


class HazardObservation(Base):
    """Normalized hazard observation from an external hazard provider."""

    __tablename__ = "hazard_observations"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    provider: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    upstream_source: Mapped[str | None] = mapped_column(String(255), nullable=True)
    observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    hazard_type: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    severity: Mapped[str | None] = mapped_column(String(64), nullable=True)
    location: Mapped[object | None] = mapped_column(
        Geometry("POINT", srid=SRID_WGS84), nullable=True
    )
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    freshness: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        Index("ix_hazard_observations_location", "location", postgresql_using="gist"),
    )


__all__ = [
    "Base",
    "Observation",
    "Incident",
    "IncidentEvent",
    "UrbanState",
    "WeatherSnapshot",
    "HydrologySnapshot",
    "HazardObservation",
    "SRID_WGS84",
]
