"""Versioned AI-analysis contract with explicit provenance and optional outputs."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domain.enums import EvidenceKind, IncidentCategory


class Detection(BaseModel):
    label: str
    confidence: float = Field(ge=0, le=1)
    bounding_box_xyxy: tuple[float, float, float, float] | None = None
    mask_reference: str | None = None


class AIAnalysisResult(BaseModel):
    """Only present model outputs are serialized; unavailable values stay null."""

    model_config = ConfigDict(extra="forbid")

    contract_version: Literal["1.0"] = "1.0"
    evidence_kind: EvidenceKind = EvidenceKind.AI_INFERENCE
    predicted_class: IncidentCategory | None = None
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


__all__ = ["AIAnalysisResult", "Detection"]
