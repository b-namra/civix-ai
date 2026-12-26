"""Provider-neutral types used by routing engines and services."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.domain.enums import (
    EvidenceStatus,
    RoadCondition,
    RoadEvidenceSource,
    RoutingMode,
    Vehicle,
)


@dataclass(frozen=True)
class RoutePoint:
    latitude: float
    longitude: float


@dataclass(frozen=True)
class TopologyNode:
    id: str
    point: RoutePoint


@dataclass(frozen=True)
class TopologyEdge:
    id: str
    physical_segment_id: str
    from_node: str
    to_node: str
    length_m: float
    speed_kph: float
    speed_source: str
    name: str | None
    highway_class: str
    geometry: tuple[RoutePoint, ...]
    one_way: bool = False
    bridge: bool = False
    flood_risk: dict[str, float] = field(default_factory=dict)
    provenance: dict[str, Any] = field(default_factory=dict)
    #: OSM ``layer``: roads on different levels (bridges, tunnels) never block each other.
    layer: int = 0
    #: ``yes``/``no``/``unknown`` per :class:`Vehicle` value; missing means ``yes``.
    access: dict[str, str] = field(default_factory=dict)
    #: ESTIMATED speed per :class:`Vehicle` value; missing falls back to ``speed_kph``.
    vehicle_speeds_kph: dict[str, float] = field(default_factory=dict)
    osm_way_ids: tuple[int, ...] = ()


@dataclass
class EvidenceRecord:
    id: str
    source_type: RoadEvidenceSource
    physical_segment_id: str
    condition: RoadCondition
    confidence: float | None
    status: EvidenceStatus
    observed_at: datetime
    expires_at: datetime
    provenance: dict[str, Any]
    location: RoutePoint | None = None
    media_reference: str | None = None
    notes: str | None = None


@dataclass(frozen=True)
class RouteExplanation:
    type: str
    message: str
    segment_id: str | None = None
    segment_name: str | None = None
    source: str | None = None
    risk_level: str | None = None


@dataclass
class CalculatedRoute:
    id: str
    mode: RoutingMode
    status: str
    origin: RoutePoint
    destination: RoutePoint
    snapped_origin: RoutePoint | None
    snapped_destination: RoutePoint | None
    origin_snap_distance_m: float | None
    destination_snap_distance_m: float | None
    edges: list[TopologyEdge]
    coordinates: list[RoutePoint]
    distance_m: float
    duration_seconds: float
    #: Modelled flood risk; ``None`` when no hazard data exists (live mode today).
    risk_score: float | None
    warnings: list[str]
    explanation: list[RouteExplanation]
    calculated_at: datetime
    frame: str
    provenance: dict[str, Any]
    vehicle: Vehicle = Vehicle.CAR
    #: Time spent finding the route, for performance reporting.
    calculation_ms: float = 0.0
    #: When the trip starts; every road was judged at the time it is reached.
    depart_at: datetime | None = None
    #: Per entry of ``edges``: the network edge index and the estimated seconds
    #: after departure when the traveller enters and leaves it.
    edge_index: list[int] = field(default_factory=list)
    edge_start_s: list[float] = field(default_factory=list)
    edge_end_s: list[float] = field(default_factory=list)
    #: Part of each stretch the route uses, metres from the stretch's first point (low, high).
    edge_span: list[tuple[float, float]] = field(default_factory=list)
