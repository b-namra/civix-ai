"""Flood-aware routing, nowcast and road-evidence API routes."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException

from app.application.routing_schemas import (
    DemoScenarioRequest,
    RerouteRequest,
    RerouteResponse,
    RoadEvidenceCreate,
    RoadEvidenceResponse,
    RouteComparisonResponse,
    RouteExplanationResponse,
    RoutePlanRequest,
    RouteResponse,
    RouteSegmentResponse,
)
from app.domain.enums import RoutingMode
from app.infrastructure.config import settings
from app.routing.demo import DEMO_LOCATIONS
from app.routing.engine import InMemoryRoutingEngine, RoutingError
from app.routing.risk import FRAMES, build_demo_grid
from app.routing.service import get_routing_service
from app.routing.types import CalculatedRoute, EvidenceRecord, RoutePoint

router = APIRouter(tags=["routing"])


def _route_response(route: CalculatedRoute) -> RouteResponse:
    return RouteResponse(
        id=route.id,
        mode=route.mode,
        status=route.status,
        geometry={
            "type": "LineString",
            "coordinates": [[point.longitude, point.latitude] for point in route.coordinates],
        },
        distance_m=route.distance_m,
        duration_seconds=route.duration_seconds,
        risk_score=route.risk_score,
        road_segments=[
            RouteSegmentResponse(
                id=edge.id,
                physical_segment_id=edge.physical_segment_id,
                name=edge.name or "Unnamed road",
                highway_class=edge.highway_class,
                length_m=edge.length_m,
                speed_kph=edge.speed_kph,
                speed_source=edge.speed_source,
                flood_risk=edge.flood_risk.get(route.frame, 0.0),
                bridge=edge.bridge,
            )
            for edge in route.edges
        ],
        warnings=route.warnings,
        explanation=[RouteExplanationResponse(**item.__dict__) for item in route.explanation],
        origin_snap_distance_m=route.origin_snap_distance_m,
        destination_snap_distance_m=route.destination_snap_distance_m,
        calculated_at=route.calculated_at,
        frame=route.frame,
        provenance=route.provenance,
        data_freshness={
            "state": "SIMULATED" if settings.routing_demo_mode else "FRESH",
            "evaluated_at": datetime.now(tz=UTC).isoformat(),
        },
    )


def _evidence_response(record: EvidenceRecord) -> RoadEvidenceResponse:
    return RoadEvidenceResponse(
        id=record.id,
        source_type=record.source_type,
        road_segment_id=record.physical_segment_id,
        condition=record.condition,
        confidence=record.confidence,
        verification_status=record.status,
        observed_at=record.observed_at,
        expires_at=record.expires_at,
        provenance=record.provenance,
        media_reference=record.media_reference,
        notes=record.notes,
    )


async def _plan(payload: RoutePlanRequest, mode: RoutingMode | None = None) -> RouteResponse:
    try:
        route = await get_routing_service().plan(
            RoutePoint(payload.origin.lat, payload.origin.lon),
            RoutePoint(payload.destination.lat, payload.destination.lon),
            mode or payload.mode,
            payload.frame,
        )
    except RoutingError as exc:
        raise HTTPException(
            status_code=422, detail={"code": exc.code, "message": str(exc)}
        ) from exc
    return _route_response(route)


@router.post("/routes/plan", response_model=RouteResponse)
async def plan_route(payload: RoutePlanRequest) -> RouteResponse:
    return await _plan(payload)


@router.post("/routes/compare", response_model=RouteComparisonResponse)
async def compare_routes(payload: RoutePlanRequest) -> RouteComparisonResponse:
    try:
        fastest, safest, comparison = await get_routing_service().compare(
            RoutePoint(payload.origin.lat, payload.origin.lon),
            RoutePoint(payload.destination.lat, payload.destination.lon),
            payload.frame,
        )
    except RoutingError as exc:
        raise HTTPException(
            status_code=422, detail={"code": exc.code, "message": str(exc)}
        ) from exc
    return RouteComparisonResponse(
        fastest=_route_response(fastest), safest=_route_response(safest), comparison=comparison
    )


@router.post("/routes/reroute", response_model=RerouteResponse)
async def reroute(payload: RerouteRequest) -> RerouteResponse:
    service = get_routing_service()
    if payload.route_id not in service.routes:
        raise HTTPException(status_code=404, detail="Route not found")
    try:
        route, affected, message = await service.reroute(payload.route_id)
    except RoutingError as exc:
        raise HTTPException(
            status_code=422, detail={"code": exc.code, "message": str(exc)}
        ) from exc
    return RerouteResponse(affected=affected, message=message, route=_route_response(route))


@router.get("/routes/{route_id}", response_model=RouteResponse)
async def get_route(route_id: str) -> RouteResponse:
    route = get_routing_service().routes.get(route_id)
    if route is None:
        raise HTTPException(status_code=404, detail="Route not found")
    return _route_response(route)


@router.get("/routing/evidence", response_model=list[RoadEvidenceResponse])
async def list_road_evidence() -> list[RoadEvidenceResponse]:
    return [_evidence_response(record) for record in get_routing_service().active_evidence()]


@router.post("/routing/evidence", response_model=RoadEvidenceResponse, status_code=201)
async def submit_road_evidence(payload: RoadEvidenceCreate) -> RoadEvidenceResponse:
    service = get_routing_service()
    engine = service.engine
    if (
        isinstance(engine, InMemoryRoutingEngine)
        and payload.road_segment_id not in engine.by_segment
    ):
        raise HTTPException(status_code=422, detail="Unknown road segment")
    record = service.submit_evidence(
        segment_id=payload.road_segment_id,
        condition=payload.condition,
        source_type=payload.source_type,
        confidence=payload.confidence,
        notes=payload.notes,
        media_reference=payload.media_reference,
    )
    return _evidence_response(record)


@router.post("/routes/demo/scenario", response_model=RoadEvidenceResponse | None)
async def activate_demo_scenario(payload: DemoScenarioRequest) -> RoadEvidenceResponse | None:
    if not settings.routing_demo_mode:
        raise HTTPException(status_code=404, detail="Demo scenarios are disabled")
    record = get_routing_service().activate_demo_scenario(payload.scenario)
    return _evidence_response(record) if record else None


@router.get("/routing/context")
async def routing_context() -> dict[str, Any]:
    service = get_routing_service()
    engine = service.engine
    if not isinstance(engine, InMemoryRoutingEngine):
        raise HTTPException(
            status_code=501, detail="Context export is not supported by this engine"
        )
    return {
        "presets": [
            {"name": name, "lat": point.latitude, "lon": point.longitude}
            for name, point in DEMO_LOCATIONS.items()
        ],
        "roads": {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "id": edge.id,
                    "properties": {
                        "id": edge.id,
                        "physical_segment_id": edge.physical_segment_id,
                        "name": edge.name or "Unnamed road",
                        "highway_class": edge.highway_class,
                        "condition": "PASSABLE",
                        "risk": edge.flood_risk.get("NOW", 0.0),
                        "source": "SIMULATED_DEMO",
                    },
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [
                            [point.longitude, point.latitude] for point in edge.geometry
                        ],
                    },
                }
                for edge in engine.edges.values()
            ],
        },
        "attribution": "© OpenStreetMap contributors",
        "topology_source": "SIMULATED_DEMO",
        "disclaimer": (
            "Demo topology follows real place coordinates but is not an authoritative OSM extract."
        ),
    }


@router.get("/risk/frames")
async def list_risk_frames() -> dict[str, Any]:
    return {
        "frames": [
            {
                "id": frame,
                "type": "PREDICTED"
                if frame.startswith("+")
                else "OBSERVED_WINDOW"
                if frame.startswith("-")
                else "MODELLED_CURRENT",
            }
            for frame in FRAMES
        ],
        "source": "MODELLED_DEMO",
    }


@router.get("/risk/grid")
async def get_risk_grid(frame: str = "NOW") -> dict[str, Any]:
    if frame.upper() not in FRAMES:
        raise HTTPException(status_code=422, detail="Unsupported nowcast frame")
    return build_demo_grid(frame.upper())
