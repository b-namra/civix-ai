"""Typed API contracts for flood-aware routing and road evidence."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

from app.domain.enums import (
    EvidenceStatus,
    RoadCondition,
    RoadEvidenceSource,
    RoutingMode,
    Vehicle,
)


class RouteCoordinate(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class RoutePlanRequest(BaseModel):
    origin: RouteCoordinate
    destination: RouteCoordinate
    mode: RoutingMode = RoutingMode.SAFEST
    vehicle: Vehicle = Vehicle.CAR
    frame: str = "NOW"
    #: Leave out to leave now. Roads are judged at the time you would reach them.
    depart_at: AwareDatetime | None = None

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
    #: Modelled flood risk, or ``None`` when there is no hazard data (live mode).
    flood_risk: float | None
    bridge: bool
    #: Whether OSM says this road suits the chosen vehicle: yes or unknown.
    access: str = "yes"
    #: True for the first and last pieces, where the trip starts or ends mid-road.
    partial: bool = False
    osm_way_ids: list[int] = Field(default_factory=list)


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
    vehicle: Vehicle = Vehicle.CAR
    status: str
    geometry: dict[str, Any]
    distance_m: float
    #: Estimated from configured speeds; not measured traffic.
    duration_seconds: float
    risk_score: float | None
    road_segments: list[RouteSegmentResponse]
    warnings: list[str]
    explanation: list[RouteExplanationResponse]
    origin_snap_distance_m: float | None
    destination_snap_distance_m: float | None
    calculated_at: datetime
    frame: str
    provenance: dict[str, Any]
    data_freshness: dict[str, Any]
    calculation_ms: float = 0.0
    depart_at: datetime | None = None
    arrive_at: datetime | None = None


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
    """A road report from the browser.

    Source, confidence and verification status are not accepted: the server sets
    them from who is signed in, so a request can't claim to be an official report.
    """

    model_config = ConfigDict(extra="forbid")

    #: The stretch, or leave it out and send GPS: the nearest road in range is used.
    road_segment_id: str | None = Field(default=None, min_length=1, max_length=128)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    condition: RoadCondition
    notes: str | None = Field(default=None, max_length=1000)
    media_reference: str | None = Field(default=None, max_length=1024)

    @model_validator(mode="after")
    def _where(self) -> RoadEvidenceCreate:
        has_gps = self.latitude is not None and self.longitude is not None
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Send both latitude and longitude, or neither")
        if self.road_segment_id is None and not has_gps:
            raise ValueError("Send road_segment_id, or latitude and longitude")
        return self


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
    #: The stretch the report is about (same as road_segment_id) and its status now:
    #: ok, caution, likely_blocked or closed. None for the older evidence list.
    road_stretch_id: str | None = None
    road_status: str | None = None
    #: How the report was linked: LINKED (with distance_m) when it came with GPS.
    road_link: dict[str, Any] | None = None


class DemoScenarioRequest(BaseModel):
    scenario: Literal["BALKHU_CLOSURE", "FLOOD_RISK_INCREASE", "ROAD_REOPENED"]
