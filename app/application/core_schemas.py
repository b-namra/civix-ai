"""Command and public-read schemas for the canonical Civix API."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

from app.domain.enums import (
    ApprovalState,
    IncidentCategory,
    PublicVisibilityState,
    ReportCategory,
    ReviewDecision,
    RoadCondition,
)
from app.domain.report_categories import incident_category

#: A category in a request: one of the six report categories (``"garbage"``,
#: ``"obstruction"``, ...) or, from older clients, an incident category name.
CategoryIn = Annotated[
    IncidentCategory,
    BeforeValidator(incident_category, json_schema_input_type=ReportCategory | IncidentCategory),
]


class ObservationCreate(BaseModel):
    source_id: str | None = Field(default=None, max_length=255)
    category_suggested: CategoryIn | None = None
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    observed_at: datetime
    description: str | None = Field(default=None, max_length=4000)
    media_asset_ids: list[str] = Field(default_factory=list, max_length=8)
    raw_metadata: dict[str, Any] = Field(default_factory=dict)
    #: What the report says about the road, if anything. Without it the category decides
    #: (see ``app/roadevidence/linking.py``); a category like dumping says nothing.
    road_condition: RoadCondition | None = None


class MediaUploadCreate(BaseModel):
    mime_type: str
    size_bytes: int = Field(gt=0)
    integrity_sha256: str = Field(pattern=r"^[0-9a-fA-F]{64}$")


class IncidentReviewCreate(BaseModel):
    decision: ReviewDecision
    category_correction: CategoryIn | None = None
    severity_correction: float | None = Field(default=None, ge=0, le=1)
    evidence_notes: str | None = Field(default=None, max_length=8000)
    verification_result: str | None = Field(default=None, max_length=64)


class VisibilityDecisionCreate(BaseModel):
    state: PublicVisibilityState
    reason_code: str | None = Field(default=None, max_length=64)
    explanation: str | None = Field(default=None, max_length=4000)

    @model_validator(mode="after")
    def suppression_is_explained(self) -> VisibilityDecisionCreate:
        if self.state is PublicVisibilityState.SUPPRESSED and (
            not self.reason_code or not self.explanation or not self.explanation.strip()
        ):
            raise ValueError("Suppression requires a reason code and explanation")
        return self


class AlertCreate(BaseModel):
    draft_text: str = Field(min_length=1, max_length=2000)
    severity: float = Field(ge=0, le=1)
    channels: list[str] = Field(default_factory=lambda: ["IN_APP"])
    expires_at: datetime | None = None


class ApprovalCommand(BaseModel):
    approval_state: ApprovalState
    explanation: str = Field(min_length=1, max_length=4000)


class IncidentAssignmentCreate(BaseModel):
    team: str = Field(min_length=2, max_length=255)
    due_at: datetime
    notes: str = Field(min_length=4, max_length=4000)
    priority: float | None = Field(default=None, ge=0, le=1)


class StartWorkCreate(BaseModel):
    notes: str | None = Field(default=None, min_length=4, max_length=4000)


class IncidentResolutionCreate(BaseModel):
    """Closing an incident needs proof: an after-photo and a note on what was done."""

    resolution_type: Literal["CLEARED", "REPAIRED", "FALSE_REPORT", "NATURALLY_SUBSIDED"]
    notes: str = Field(min_length=4, max_length=4000)
    after_photo_media_asset_id: UUID
    evidence_media_asset_ids: list[UUID] = Field(default_factory=list, max_length=8)


class RoutingActionCreate(BaseModel):
    trigger_incident_ids: list[UUID] = Field(min_length=1)
    affected_road_segment_ids: list[UUID] = Field(min_length=1)
    proposed_restrictions: dict[str, Any]
    generated_alternatives: list[dict[str, Any]] = Field(default_factory=list)
    valid_from: datetime
    valid_until: datetime | None = None

    @model_validator(mode="after")
    def valid_window(self) -> RoutingActionCreate:
        if self.valid_until is not None and self.valid_until <= self.valid_from:
            raise ValueError("valid_until must be after valid_from")
        return self


class PublicIncident(BaseModel):
    """Deliberately excludes actors, raw payloads, private media, and audit data."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    category: IncidentCategory
    subtype: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    severity: float | None = None
    confidence: float | None = None
    first_seen_at: datetime | None = None
    last_seen_at: datetime | None = None
    public_state: PublicVisibilityState
    status: str
    observation_count: int
    public_media: list[str] = Field(default_factory=list)


__all__ = [
    "AlertCreate",
    "ApprovalCommand",
    "IncidentReviewCreate",
    "IncidentAssignmentCreate",
    "IncidentResolutionCreate",
    "MediaUploadCreate",
    "ObservationCreate",
    "PublicIncident",
    "RoutingActionCreate",
    "StartWorkCreate",
    "VisibilityDecisionCreate",
]
