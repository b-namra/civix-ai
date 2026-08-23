"""Typed API contracts for flood-aware routing and road evidence."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.domain.enums import EvidenceStatus, RoadCondition, RoadEvidenceSource, RoutingMode


class RouteCoordinate(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class RoutePlanRequest(BaseModel):
    origin: RouteCoordinate
    destination: RouteCoordinate
    mode: RoutingMode = RoutingMode.SAFEST
    frame: str = "NOW"

    @field_validator("frame")
    @classmethod
    def validate_frame(cls, value: str) -> str:
        normalized = value.upper()
        if normalized not in {"-3H", "-1H", "NOW", "+1H", "+3H", "+6H"}:
            raise ValueError("Unsupported nowcast frame")
        return normalized


class RouteSegmentResponse(BaseModel):
    id: str
    physical_segment_id: str
    name: str
    highway_class: str
    length_m: float
    speed_kph: float
    speed_source: str
    flood_risk: float
    bridge: bool


class RouteExplanationResponse(BaseModel):
    type: str
    message: str
    segment_id: str | None = None
    segment_name: str | None = None
    source: str | None = None
    risk_level: str | None = None


class RouteResponse(BaseModel):
    id: str
    mode: RoutingMode
    status: str
    geometry: dict[str, Any]
    distance_m: float
    duration_seconds: float
    risk_score: float
    road_segments: list[RouteSegmentResponse]
    warnings: list[str]
    explanation: list[RouteExplanationResponse]
    origin_snap_distance_m: float | None
    destination_snap_distance_m: float | None
    calculated_at: datetime
    frame: str
    provenance: dict[str, Any]
    data_freshness: dict[str, Any]


class RouteComparisonResponse(BaseModel):
    fastest: RouteResponse
    safest: RouteResponse
    comparison: dict[str, float | int]


class RerouteRequest(BaseModel):
    route_id: str


class RerouteResponse(BaseModel):
    affected: bool
    message: str
    route: RouteResponse


class RoadEvidenceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    road_segment_id: str = Field(min_length=1, max_length=128)
    condition: RoadCondition
    source_type: RoadEvidenceSource = RoadEvidenceSource.CITIZEN_REPORT
    confidence: float | None = Field(default=None, ge=0, le=1)
    notes: str | None = Field(default=None, max_length=1000)
    media_reference: str | None = Field(default=None, max_length=1024)


class RoadEvidenceResponse(BaseModel):
    id: str
    source_type: RoadEvidenceSource
    road_segment_id: str
    condition: RoadCondition
    confidence: float | None
    verification_status: EvidenceStatus
    observed_at: datetime
    expires_at: datetime
    provenance: dict[str, Any]
    media_reference: str | None
    notes: str | None


class DemoScenarioRequest(BaseModel):
    scenario: Literal["BALKHU_CLOSURE", "FLOOD_RISK_INCREASE", "ROAD_REOPENED"]
