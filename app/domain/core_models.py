"""Canonical Civix operational, review, visibility, and audit models.

The original Phase 0 tables remain usable.  These additive models supply the
tenant, evidence, human-review, publication, notification, and reproducibility
boundaries required by the full Civix observation-to-resolution lifecycle.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from geoalchemy2 import Geometry
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.base import Base
from app.domain.enums import (
    ApprovalState,
    EvidenceKind,
    FusionDecision,
    HeatmapType,
    IncidentCategory,
    PublicVisibilityState,
    ReviewDecision,
    RoadOperationalState,
    UserRole,
)

SRID_WGS84 = 4326


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


class Municipality(Base):
    __tablename__ = "municipalities"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    name_ne: Mapped[str | None] = mapped_column(String(255))
    boundary: Mapped[object | None] = mapped_column(
        Geometry("MULTIPOLYGON", srid=SRID_WGS84, spatial_index=False)
    )
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="Asia/Kathmandu")
    configuration: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (Index("ix_municipalities_boundary", "boundary", postgresql_using="gist"),)


class Ward(Base):
    __tablename__ = "wards"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    municipality_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("municipalities.id", ondelete="CASCADE"), nullable=False, index=True
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str | None] = mapped_column(String(255))
    name_ne: Mapped[str | None] = mapped_column(String(255))
    geometry: Mapped[object] = mapped_column(
        Geometry("MULTIPOLYGON", srid=SRID_WGS84, spatial_index=False), nullable=False
    )
    source_version: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("municipality_id", "code", name="uq_wards_municipality_code"),
        Index("ix_wards_geometry", "geometry", postgresql_using="gist"),
    )


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    external_subject: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    municipality_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("municipalities.id", ondelete="SET NULL"), index=True
    )
    role: Mapped[UserRole] = mapped_column(nullable=False, index=True)
    display_name: Mapped[str | None] = mapped_column(String(255))
    email_hash: Mapped[str | None] = mapped_column(String(128), unique=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    mfa_enrolled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    #: A staff account limited to the wards in ``staff_wards``. Stored, so an account
    #: whose wards are all deleted keeps no access rather than gaining its whole
    #: municipality; only an administrator can make an account municipality-wide.
    ward_limited: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class StaffWard(Base):
    """A ward of a ward-limited staff account (``users.ward_limited``)."""

    __tablename__ = "staff_wards"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    ward_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("wards.id", ondelete="CASCADE"), primary_key=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MediaAsset(Base):
    __tablename__ = "media_assets"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    storage_key: Mapped[str] = mapped_column(String(1024), unique=True, nullable=False)
    mime_type: Mapped[str] = mapped_column(String(255), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    original_storage_key: Mapped[str | None] = mapped_column(String(1024))
    public_storage_key: Mapped[str | None] = mapped_column(String(1024))
    thumbnail_storage_key: Mapped[str | None] = mapped_column(String(1024))
    integrity_sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    processing_state: Mapped[str] = mapped_column(String(64), nullable=False, default="PENDING")
    privacy_processing_state: Mapped[str] = mapped_column(
        String(64), nullable=False, default="PENDING"
    )
    #: Staff chose to show this photo to the public (migration 0022). Off by default.
    shown_publicly: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    shown_publicly_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    shown_publicly_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ObservationMedia(Base):
    __tablename__ = "observation_media"

    observation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("observations.id", ondelete="CASCADE"), primary_key=True
    )
    media_asset_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("media_assets.id", ondelete="RESTRICT"), primary_key=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # How, when and where the app says the photo was taken (``app/photocapture``).
    # Recorded by the app, not proof. Deleted with the photo's link row.
    capture_source: Mapped[str] = mapped_column(
        String(16), nullable=False, default="upload", server_default=text("'upload'")
    )
    captured_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    capture_latitude: Mapped[float | None] = mapped_column(Float)
    capture_longitude: Mapped[float | None] = mapped_column(Float)
    capture_accuracy_m: Mapped[float | None] = mapped_column(Float)
    capture_heading: Mapped[float | None] = mapped_column(Float)
    #: When the server received the photo with its report.
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: ``ok``, ``sent_later``, ``mismatch`` or ``unknown`` (no time recorded).
    capture_time_check: Mapped[str] = mapped_column(
        String(16), nullable=False, default="unknown", server_default=text("'unknown'")
    )
    #: Metres between where the photo was taken and the report's pin.
    capture_distance_m: Mapped[float | None] = mapped_column(Float)
    #: Farther from the pin than 100 m plus the phone's accuracy: for staff to look at.
    capture_far_from_pin: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    #: The named road and ward at the photo's position, from the imported map.
    capture_road_name: Mapped[str | None] = mapped_column(String(255))
    capture_ward_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("wards.id", ondelete="SET NULL")
    )


class IncidentObservation(Base):
    """Reversible, explained evidence linkage; an observation is not an incident."""

    __tablename__ = "incident_observations"

    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), primary_key=True
    )
    observation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("observations.id", ondelete="RESTRICT"), primary_key=True
    )
    fusion_decision: Mapped[FusionDecision] = mapped_column(nullable=False)
    fusion_score: Mapped[float | None] = mapped_column(Float)
    score_version: Mapped[str] = mapped_column(String(64), nullable=False)
    explanation: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    linked_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AIAnalysis(Base):
    __tablename__ = "ai_analyses"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    observation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("observations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    evidence_kind: Mapped[EvidenceKind] = mapped_column(
        nullable=False, default=EvidenceKind.AI_INFERENCE
    )
    predicted_class: Mapped[IncidentCategory | None]
    confidence: Mapped[float | None] = mapped_column(Float)
    detections: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    visual_severity: Mapped[float | None] = mapped_column(Float)
    road_coverage_estimate: Mapped[float | None] = mapped_column(Float)
    accessibility_effect: Mapped[str | None] = mapped_column(String(64))
    damage_extent: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    image_quality: Mapped[float | None] = mapped_column(Float)
    uncertainty: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    model_version: Mapped[str] = mapped_column(String(128), nullable=False)
    input_media_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    inferred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class IncidentReview(Base):
    __tablename__ = "incident_reviews"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    reviewer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    ai_recommendation: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    decision: Mapped[ReviewDecision] = mapped_column(nullable=False)
    category_correction: Mapped[IncidentCategory | None]
    severity_correction: Mapped[float | None] = mapped_column(Float)
    evidence_notes: Mapped[str | None] = mapped_column(Text)
    verification_result: Mapped[str | None] = mapped_column(String(64))
    policy_version: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PublicVisibilityDecision(Base):
    __tablename__ = "public_visibility_decisions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    state: Mapped[PublicVisibilityState] = mapped_column(nullable=False, index=True)
    reviewer_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    reason_code: Mapped[str | None] = mapped_column(String(64))
    explanation: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "state != 'SUPPRESSED' OR "
            "(reviewer_id IS NOT NULL AND reason_code IS NOT NULL "
            "AND explanation IS NOT NULL AND length(trim(explanation)) > 0)",
            name="ck_visibility_suppression_explained",
        ),
    )


class ReviewPolicy(Base):
    __tablename__ = "review_policies"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    municipality_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("municipalities.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version: Mapped[str] = mapped_column(String(64), nullable=False)
    rules: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("municipality_id", "version", name="uq_review_policy_version"),
    )


class Alert(Base):
    __tablename__ = "alerts"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    geographic_target: Mapped[object | None] = mapped_column(
        Geometry("GEOMETRY", srid=SRID_WGS84, spatial_index=False)
    )
    draft_text: Mapped[str] = mapped_column(Text, nullable=False)
    generated_by: Mapped[str] = mapped_column(String(64), nullable=False)
    approval_state: Mapped[ApprovalState] = mapped_column(
        nullable=False, default=ApprovalState.DRAFT
    )
    approved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    severity: Mapped[float] = mapped_column(Float, nullable=False)
    channels: Mapped[list[str]] = mapped_column(ARRAY(String(32)), nullable=False, default=list)

    __table_args__ = (
        Index("ix_alerts_geographic_target", "geographic_target", postgresql_using="gist"),
    )


class RoadState(Base):
    __tablename__ = "road_states"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    road_segment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("road_segments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    incident_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("incidents.id", ondelete="SET NULL"), index=True
    )
    state: Mapped[RoadOperationalState] = mapped_column(nullable=False, index=True)
    provenance: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    valid_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class RoutingAction(Base):
    __tablename__ = "routing_actions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    trigger_incident_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(PGUUID(as_uuid=True)), nullable=False
    )
    affected_road_segment_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(PGUUID(as_uuid=True)), nullable=False
    )
    proposed_restrictions: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    generated_alternatives: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    approval_state: Mapped[ApprovalState] = mapped_column(
        nullable=False, default=ApprovalState.DRAFT
    )
    approved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    valid_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UrbanStateSnapshot(Base):
    __tablename__ = "urban_state_snapshots"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    municipality_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("municipalities.id", ondelete="CASCADE"), nullable=False, index=True
    )
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    state: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    source_versions: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    workflow_event_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("domain_events.id", ondelete="SET NULL")
    )


class HeatmapCell(Base):
    __tablename__ = "heatmap_cells"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    municipality_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("municipalities.id", ondelete="CASCADE"), nullable=False, index=True
    )
    heatmap_type: Mapped[HeatmapType] = mapped_column(nullable=False, index=True)
    geometry: Mapped[object] = mapped_column(
        Geometry("POLYGON", srid=SRID_WGS84, spatial_index=False), nullable=False
    )
    score: Mapped[float] = mapped_column(Float, nullable=False)
    components: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    contributing_incident_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    score_version: Mapped[str] = mapped_column(String(64), nullable=False)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (Index("ix_heatmap_cells_geometry", "geometry", postgresql_using="gist"),)


class ProviderHealth(Base):
    __tablename__ = "provider_health"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    provider: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    capability: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_failure_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    freshness_seconds: Mapped[int | None] = mapped_column(Integer)
    failure_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    detail: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        UniqueConstraint("provider", "capability", name="uq_provider_health_capability"),
    )


class NotificationSubscription(Base):
    __tablename__ = "notification_subscriptions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    area: Mapped[object] = mapped_column(Geometry("GEOMETRY", srid=SRID_WGS84), nullable=False)
    alert_types: Mapped[list[str]] = mapped_column(ARRAY(String(64)), nullable=False)
    channels: Mapped[list[str]] = mapped_column(ARRAY(String(32)), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    subscription_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("notification_subscriptions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    alert_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("alerts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    delivery_state: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING")
    provider_message_id: Mapped[str | None] = mapped_column(String(255))
    attempted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failure_detail: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class DomainEvent(Base):
    """Transactional outbox record consumed idempotently by background workers."""

    __tablename__ = "domain_events"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    aggregate_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    aggregate_id: Mapped[uuid.UUID] = mapped_column(nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    municipality_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("municipalities.id", ondelete="SET NULL"), index=True
    )
    action: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(128), nullable=False)
    previous_value: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    new_value: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    reason: Mapped[str | None] = mapped_column(Text)
    request_id: Mapped[str | None] = mapped_column(String(128))
    ip_hash: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )


__all__ = [
    "AIAnalysis",
    "Alert",
    "AuditLog",
    "DomainEvent",
    "HeatmapCell",
    "IncidentObservation",
    "IncidentReview",
    "MediaAsset",
    "Municipality",
    "Notification",
    "NotificationSubscription",
    "ObservationMedia",
    "ProviderHealth",
    "PublicVisibilityDecision",
    "ReviewPolicy",
    "RoadState",
    "RoutingAction",
    "UrbanStateSnapshot",
    "User",
    "Ward",
]
