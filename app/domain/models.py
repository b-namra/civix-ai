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
    BigInteger,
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

from app.domain import core_models as core_models  # noqa: F401
from app.domain.base import Base
from app.domain.enums import (
    EvidenceStatus,
    IncidentCategory,
    IncidentStatus,
    ObservationDataType,
    ObservationSourceType,
    ObservationVerificationState,
    PublicVerificationState,
    PublicVisibilityState,
    RoadCondition,
    RoadEvidenceSource,
    RoutingMode,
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
    municipality_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("municipalities.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    submitting_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    source_type: Mapped[ObservationSourceType] = mapped_column(nullable=False)
    source_provider_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    data_type: Mapped[ObservationDataType] = mapped_column(nullable=False)
    event_category: Mapped[IncidentCategory | None] = mapped_column(nullable=True)
    submitter_category: Mapped[IncidentCategory | None] = mapped_column(nullable=True)
    ai_category: Mapped[IncidentCategory | None] = mapped_column(nullable=True)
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
    source_quality: Mapped[float | None] = mapped_column(Float, nullable=True)
    verification_state: Mapped[ObservationVerificationState] = mapped_column(
        nullable=False, default=ObservationVerificationState.UNREVIEWED
    )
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

    __table_args__ = (Index("ix_observations_location", "location", postgresql_using="gist"),)


class Incident(Base):
    """A deduplicated, canonical real-world civic event.

    An incident aggregates one or more :class:`Observation` records that refer
    to the same underlying real-world situation. Its lifecycle is captured by an
    append-only list of :class:`IncidentEvent` rows.
    """

    __tablename__ = "incidents"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    municipality_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("municipalities.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    canonical_category: Mapped[IncidentCategory] = mapped_column(nullable=False, index=True)
    subtype: Mapped[str | None] = mapped_column(String(128), nullable=True)
    location: Mapped[object | None] = mapped_column(
        Geometry("POINT", srid=SRID_WGS84), nullable=True
    )
    status: Mapped[IncidentStatus] = mapped_column(
        nullable=False, default=IncidentStatus.DETECTED, index=True
    )
    severity_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    visual_severity: Mapped[float | None] = mapped_column(Float, nullable=True)
    impact_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    priority_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    recurrence_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    first_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    observation_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    road_segment_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("road_segments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    ward_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("wards.id", ondelete="SET NULL"), nullable=True, index=True
    )
    public_visibility_status: Mapped[PublicVisibilityState] = mapped_column(
        nullable=False, default=PublicVisibilityState.PRIVATE_REVIEW, index=True
    )
    public_verification_status: Mapped[PublicVerificationState] = mapped_column(
        nullable=False, default=PublicVerificationState.UNVERIFIED
    )
    operational_status: Mapped[str | None] = mapped_column(String(64), nullable=True)
    assigned_entity: Mapped[str | None] = mapped_column(String(255), nullable=True)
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

    __table_args__ = (Index("ix_incidents_location", "location", postgresql_using="gist"),)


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
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    explanation: Mapped[str | None] = mapped_column(Text, nullable=True)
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

    __table_args__ = (Index("ix_urban_states_location", "location", postgresql_using="gist"),)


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

    __table_args__ = (Index("ix_weather_snapshots_location", "location", postgresql_using="gist"),)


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


class RoutingNode(Base):
    """A routable topology node imported from an attributed road dataset."""

    __tablename__ = "routing_nodes"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    external_id: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    location: Mapped[object] = mapped_column(Geometry("POINT", srid=SRID_WGS84), nullable=False)
    source: Mapped[str] = mapped_column(String(64), nullable=False, default="OpenStreetMap")
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    import_version: Mapped[str] = mapped_column(String(128), nullable=False)
    source_tags: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)

    __table_args__ = (Index("ix_routing_nodes_location", "location", postgresql_using="gist"),)


class RoutingEdge(Base):
    """A directed routing edge with travel-cost and OSM provenance attributes."""

    __tablename__ = "routing_edges"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    external_id: Mapped[str] = mapped_column(String(160), unique=True, nullable=False, index=True)
    physical_segment_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    from_node_id: Mapped[str] = mapped_column(
        ForeignKey("routing_nodes.external_id", ondelete="CASCADE"), nullable=False, index=True
    )
    to_node_id: Mapped[str] = mapped_column(
        ForeignKey("routing_nodes.external_id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    highway_class: Mapped[str] = mapped_column(String(64), nullable=False)
    length_m: Mapped[float] = mapped_column(Float, nullable=False)
    speed_kph: Mapped[float] = mapped_column(Float, nullable=False)
    speed_source: Mapped[str] = mapped_column(String(128), nullable=False)
    one_way: Mapped[bool] = mapped_column(nullable=False, default=False)
    bridge: Mapped[bool] = mapped_column(nullable=False, default=False)
    #: OSM ``layer`` (0 when untagged); bridges and tunnels sit on other levels.
    layer: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: Whether this direction suits each vehicle: ``yes``, ``no`` or ``unknown``.
    access_car: Mapped[str] = mapped_column(String(8), nullable=False, default="unknown")
    access_motorcycle: Mapped[str] = mapped_column(String(8), nullable=False, default="unknown")
    access_foot: Mapped[str] = mapped_column(String(8), nullable=False, default="unknown")
    #: ``speed_kph`` is the car estimate; these are the motorbike and walking estimates.
    speed_motorcycle_kph: Mapped[float | None] = mapped_column(Float, nullable=True)
    speed_foot_kph: Mapped[float | None] = mapped_column(Float, nullable=True)
    #: Every OSM way that this junction-to-junction stretch was built from.
    osm_way_ids: Mapped[list[int] | None] = mapped_column(JSONB, nullable=True)
    geometry: Mapped[object] = mapped_column(
        Geometry("LINESTRING", srid=SRID_WGS84), nullable=False
    )
    source: Mapped[str] = mapped_column(String(64), nullable=False, default="OpenStreetMap")
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    import_version: Mapped[str] = mapped_column(String(128), nullable=False)
    source_tags: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)

    __table_args__ = (Index("ix_routing_edges_geometry", "geometry", postgresql_using="gist"),)


class RoutingImport(Base):
    """One completed road-network import; the newest row is the active map."""

    __tablename__ = "routing_imports"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    import_version: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    source: Mapped[str] = mapped_column(String(64), nullable=False, default="OpenStreetMap")
    source_file: Mapped[str | None] = mapped_column(String(512), nullable=True)
    #: Timestamp of the OSM data itself (Overpass ``osm_base``), when known.
    osm_base: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    bounds: Mapped[dict[str, float]] = mapped_column(JSONB, nullable=False)
    counts: Mapped[dict[str, int]] = mapped_column(JSONB, nullable=False)
    imported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )


class RoadConditionEvidence(Base):
    """Time-bounded evidence that may influence road risk and closures."""

    __tablename__ = "road_condition_evidence"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    source_type: Mapped[RoadEvidenceSource] = mapped_column(nullable=False, index=True)
    road_segment_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    location: Mapped[object | None] = mapped_column(
        Geometry("POINT", srid=SRID_WGS84), nullable=True
    )
    condition: Mapped[RoadCondition] = mapped_column(nullable=False, index=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    verification_status: Mapped[EvidenceStatus] = mapped_column(
        nullable=False, default=EvidenceStatus.PENDING, index=True
    )
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    provenance: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    media_reference: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (Index("ix_road_evidence_location", "location", postgresql_using="gist"),)


class RoadRiskState(Base):
    """Persisted derived risk state for a physical road segment and time frame."""

    __tablename__ = "road_risk_states"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    road_segment_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    frame: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    risk_score: Mapped[float] = mapped_column(Float, nullable=False)
    risk_level: Mapped[str] = mapped_column(String(32), nullable=False)
    contributing_factors: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    provenance: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RouteRequest(Base):
    """Auditable persisted route calculation result."""

    __tablename__ = "route_requests"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    mode: Mapped[RoutingMode] = mapped_column(nullable=False, index=True)
    origin: Mapped[object] = mapped_column(Geometry("POINT", srid=SRID_WGS84), nullable=False)
    destination: Mapped[object] = mapped_column(Geometry("POINT", srid=SRID_WGS84), nullable=False)
    route_geometry: Mapped[object | None] = mapped_column(
        Geometry("LINESTRING", srid=SRID_WGS84), nullable=True
    )
    distance_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    risk_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    result_metadata: Mapped[dict[str, Any] | None] = mapped_column("metadata", JSONB, nullable=True)
    calculated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    data_freshness: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)

    __table_args__ = (
        Index("ix_route_requests_origin", "origin", postgresql_using="gist"),
        Index("ix_route_requests_destination", "destination", postgresql_using="gist"),
        Index("ix_route_requests_geometry", "route_geometry", postgresql_using="gist"),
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
    "RoutingNode",
    "RoutingEdge",
    "RoadConditionEvidence",
    "RoadRiskState",
    "RouteRequest",
    "SRID_WGS84",
]


class AccountCredential(Base):
    """Password login for any user: official, citizen or the mobile app.

    Officials are created by an administrator script; citizens may sign up.
    The user's role always comes from ``users``, never from the login request.
    """

    __tablename__ = "account_credentials"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    #: ``scrypt$n$r$p$salt$hash``; see :mod:`app.security.passwords`.
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    failed_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    password_changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class AccountSession(Base):
    """A signed-in user on the web or the mobile app. Only the token's SHA-256 is stored."""

    __tablename__ = "account_sessions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: ``WEB`` or ``MOBILE``; only changes how long a citizen session lasts.
    client: Mapped[str] = mapped_column(String(16), nullable=False, default="WEB")


#: Older names, kept so existing imports keep working.
OfficialCredential = AccountCredential
OfficialSession = AccountSession


class RoadUpdate(Base):
    """An official closure, restriction, one-way change or slowdown. Never deleted."""

    __tablename__ = "road_updates"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    municipality_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("municipalities.id"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    cause: Mapped[str] = mapped_column(String(32), nullable=False)
    #: ``[{"stretch_id": ..., "direction": "BOTH"|"FORWARD"|"BACKWARD"}, ...]``
    segments: Mapped[list[dict[str, str]]] = mapped_column(JSONB, nullable=False)
    allowed_vehicles: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    slowdown_factor: Mapped[float | None] = mapped_column(Float)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expected_end_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(Text)
    road_names: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    #: GeoJSON MultiLineString snapshot, so the update still shows after a map re-import.
    geometry: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    import_version: Mapped[str | None] = mapped_column(String(128))
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    updated_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class RoadUpdateEvent(Base):
    """Append-only history of a road update (the database refuses edits and deletes)."""

    __tablename__ = "road_update_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    road_update_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("road_updates.id"), nullable=False, index=True
    )
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    actor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    before: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    after: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)


class RoadEvidenceRow(Base):
    """One piece of evidence about a road stretch, as the server received it.

    ``trust`` is set by the server from who sent it (never from the request):
    ``OFFICIAL`` only for an official closure entered by a signed-in official,
    ``SIGNED_IN`` for a report from any signed-in account, ``ANONYMOUS`` for no
    login and ``MODEL`` for photo-model results.
    Rows are never edited; a newer row from the same source replaces the older.
    """

    __tablename__ = "road_evidence"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    stretch_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    trust: Mapped[str] = mapped_column(String(16), nullable=False)
    condition: Mapped[str] = mapped_column(String(16), nullable=False)
    confidence: Mapped[float | None] = mapped_column(Float)
    #: Who counts as one independent source: a user id, ``anonymous`` or a photo hash.
    source_key: Mapped[str] = mapped_column(String(160), nullable=False)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class RoadAssessment(Base):
    """The evidence service's verdict for a stretch: status, confidence and why."""

    __tablename__ = "road_assessments"
    __table_args__ = (Index("ix_road_assessments_stretch_time", "stretch_id", "assessed_at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    stretch_id: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    reasons: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    evidence_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    assessed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class RoadStretchRisk(Base):
    """Passability risk per stretch, made outside the app (no model code here)."""

    __tablename__ = "road_stretch_risk"

    road_stretch_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    risk: Mapped[float] = mapped_column(Float, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    assessed: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    source: Mapped[str | None] = mapped_column(String(255))
    loaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
