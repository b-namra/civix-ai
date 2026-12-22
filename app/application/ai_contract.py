"""Versioned AI-analysis contract with explicit provenance and optional outputs.

Contract 2.0 (current): a photo model predicts one of the six report categories
(``ReportCategory``), in the class order ``PHOTO_CLASSES_V2``:
``road_damage, garbage, illegal_dumping, waterlogging, obstruction, other``.
``class_scores``, when given, has one score per class in that order. The stored
incident category (``predicted_class``) is filled in from the report category, so
what is saved stays in the finer ``IncidentCategory`` set.

Contract 1.0 (older results) predicted an ``IncidentCategory`` directly. It is
still read (``read_analysis``) and given the report category it maps to.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domain.enums import EvidenceKind, IncidentCategory, ReportCategory
from app.domain.report_categories import DEFAULT_INCIDENT, PHOTO_CLASSES_V2, report_category

CONTRACT_VERSION = "2.0"


class Detection(BaseModel):
    label: str
    confidence: float = Field(ge=0, le=1)
    bounding_box_xyxy: tuple[float, float, float, float] | None = None
    mask_reference: str | None = None


class _Common(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence_kind: EvidenceKind = EvidenceKind.AI_INFERENCE
    confidence: float | None = Field(default=None, ge=0, le=1)
    detections: list[Detection] = Field(default_factory=list)
    visual_severity: float | None = Field(default=None, ge=0, le=1)
    road_coverage_estimate: float | None = Field(default=None, ge=0, le=1)
    apparent_accessibility_effect: str | None = None
    damage_extent: dict[str, Any] | None = None
    image_quality: float | None = Field(default=None, ge=0, le=1)
    uncertainty: dict[str, Any] | None = None
    model_version: str
    input_media_hash: str
    inference_timestamp: datetime


class AIAnalysisResultV1(_Common):
    """Contract 1.0, kept so older results stay readable."""

    contract_version: Literal["1.0"] = "1.0"
    predicted_class: IncidentCategory | None = None


class AIAnalysisResult(_Common):
    """Contract 2.0. Only present model outputs are serialized; unavailable values stay null."""

    contract_version: Literal["2.0"] = "2.0"
    #: The predicted report category, one of ``PHOTO_CLASSES_V2``.
    predicted_category: ReportCategory | None = None
    #: One score (0 to 1) per class, in ``PHOTO_CLASSES_V2`` order, if the model gives them.
    class_scores: list[float] | None = None
    #: The incident category stored for it. Filled in from ``predicted_category``.
    predicted_class: IncidentCategory | None = None

    @model_validator(mode="after")
    def _consistent(self) -> AIAnalysisResult:
        if self.class_scores is not None:
            if len(self.class_scores) != len(PHOTO_CLASSES_V2):
                raise ValueError(
                    f"class_scores needs {len(PHOTO_CLASSES_V2)} scores, in the order "
                    + ", ".join(c.value for c in PHOTO_CLASSES_V2)
                )
            if any(not 0 <= score <= 1 for score in self.class_scores):
                raise ValueError("class_scores must each be between 0 and 1")
            if self.predicted_category is None:
                best = max(range(len(self.class_scores)), key=self.class_scores.__getitem__)
                self.predicted_category = PHOTO_CLASSES_V2[best]
        if self.predicted_category is None:
            if self.predicted_class is not None:
                self.predicted_category = report_category(self.predicted_class)
        elif self.predicted_class is None:
            self.predicted_class = DEFAULT_INCIDENT[self.predicted_category]
        elif report_category(self.predicted_class) != self.predicted_category:
            raise ValueError("predicted_class doesn't belong to predicted_category")
        return self


def read_analysis(data: dict[str, Any]) -> AIAnalysisResult:
    """Read a result of either contract version as a 2.0 result."""
    if str(data.get("contract_version", "1.0")) == "1.0":
        old = AIAnalysisResultV1.model_validate(data)
        values = old.model_dump(exclude={"contract_version"})
        return AIAnalysisResult.model_validate(values)
    return AIAnalysisResult.model_validate(data)


__all__ = [
    "CONTRACT_VERSION",
    "PHOTO_CLASSES_V2",
    "AIAnalysisResult",
    "AIAnalysisResultV1",
    "Detection",
    "read_analysis",
]
