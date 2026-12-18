"""API contracts for road evidence, the trust verdicts and replay."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from app.domain.enums import RoadCondition
from app.evidence.trust import Assessment, Evidence


class RoadReportCreate(BaseModel):
    """A person's report. There is no field for source, trust or confidence:
    the server sets trust from the login, so a request can't claim to be official."""

    model_config = ConfigDict(extra="forbid")

    stretch_id: str = Field(min_length=1, max_length=128)
    condition: RoadCondition
    notes: str | None = Field(default=None, max_length=1000)
    media_reference: str | None = Field(default=None, max_length=1024)


class ReasonView(BaseModel):
    code: str
    message: str


class AssessmentView(BaseModel):
    stretch_id: str
    status: str
    confidence: float
    condition: str | None
    reasons: list[ReasonView]
    evidence_count: int
    assessed_at: datetime
    valid_until: datetime | None

    @classmethod
    def of(cls, item: Assessment) -> AssessmentView:
        return cls(
            stretch_id=item.stretch_id,
            status=item.status.value,
            confidence=item.confidence,
            condition=item.condition.value if item.condition else None,
            reasons=[ReasonView(code=r.code, message=r.message) for r in item.reasons],
            evidence_count=len(item.evidence_ids),
            assessed_at=item.assessed_at,
            valid_until=item.valid_until,
        )


class EvidenceView(BaseModel):
    id: str
    stretch_id: str
    kind: str
    trust: str
    condition: str
    observed_at: datetime

    @classmethod
    def of(cls, item: Evidence) -> EvidenceView:
        return cls(
            id=item.id,
            stretch_id=item.stretch_id,
            kind=item.kind.value,
            trust=item.trust.value,
            condition=item.condition.value,
            observed_at=item.observed_at,
        )


class RoadReportResponse(BaseModel):
    evidence: EvidenceView
    assessment: AssessmentView


# ---------------------------------------------------------------------- replay


class ReplayEvent(BaseModel):
    """One timed event. ``type`` decides which other fields are needed."""

    model_config = ConfigDict(extra="forbid")

    at: AwareDatetime
    type: Literal["CLOSURE", "CLOSURE_END", "REPORT", "PHOTO", "RAINFALL"]
    stretch_ids: list[str] = Field(default_factory=list, max_length=500)
    #: REPORT: what the person saw. PHOTO: what the photo model said.
    condition: RoadCondition | None = None
    #: REPORT: ``SIGNED_IN`` or ``ANONYMOUS``. Replay only; nothing is stored.
    reporter: Literal["SIGNED_IN", "ANONYMOUS"] = "ANONYMOUS"
    #: REPORT/PHOTO: a label that says which events came from the same person.
    source: str | None = Field(default=None, max_length=80)
    #: PHOTO: the model's confidence.
    confidence: float | None = Field(default=None, ge=0, le=1)
    #: RAINFALL: millimetres per hour.
    mm_per_hour: float | None = Field(default=None, ge=0, le=500)
    #: CLOSURE: when it is expected to end (or send a CLOSURE_END later).
    until: AwareDatetime | None = None
    label: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _needs(self) -> ReplayEvent:
        if self.type == "RAINFALL":
            if self.mm_per_hour is None:
                raise ValueError("RAINFALL needs mm_per_hour")
        elif not self.stretch_ids:
            raise ValueError(f"{self.type} needs stretch_ids")
        if self.type in {"REPORT", "PHOTO"} and self.condition is None:
            raise ValueError(f"{self.type} needs condition")
        if self.type == "PHOTO" and self.confidence is None:
            raise ValueError("PHOTO needs confidence")
        return self


class ReplayRiskRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    road_stretch_id: str
    risk: float = Field(ge=0, le=1)
    confidence: float = Field(ge=0, le=1)
    assessed: AwareDatetime


class ReplayRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, max_length=200)
    events: list[ReplayEvent] = Field(min_length=1, max_length=5000)
    #: Also show the picture every this many minutes between events (0: events only).
    step_minutes: float = Field(default=0, ge=0, le=1440)
    #: Keep playing until this time (default: the last event).
    until: AwareDatetime | None = None
    #: Risk rows to use instead of the server's risk table (``None``: the server's).
    risk_rows: list[ReplayRiskRow] | None = Field(default=None, max_length=50_000)
    #: Add each changed stretch's line so a map can draw the frames.
    include_geometry: bool = False


class ReplayChange(BaseModel):
    stretch_id: str
    status: str
    confidence: float
    previous_status: str
    reasons: list[ReasonView]
    road_name: str | None = None
    geometry: dict[str, Any] | None = None


class ReplayFrame(BaseModel):
    at: datetime
    events: list[str]
    rainfall_mm_per_hour: float | None
    counts: dict[str, int]
    changes: list[ReplayChange]


class ReplayResponse(BaseModel):
    mode: Literal["REPLAY"] = "REPLAY"
    title: str | None
    notice: str
    started_at: datetime
    ended_at: datetime
    frames: list[ReplayFrame]
