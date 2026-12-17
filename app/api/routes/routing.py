"""Routing, road-evidence and (demo-only) flood nowcast API routes.

In live mode (the default) routes come from the imported OpenStreetMap network
and no flood risk is shown, because there is no hazard data yet. The demo
fixture and its simulated risk grid exist only when ``routing_demo_mode`` is on.
"""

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
from app.domain.enums import RoadEvidenceSource, RoutingMode
from app.routing.demo import DEMO_LOCATIONS
from app.routing.engine import RoutingError
from app.routing.risk import FRAMES, build_demo_grid
from app.routing.service import RoutingService, get_routing_service
from app.routing.types import CalculatedRoute, EvidenceRecord, RoutePoint

router = APIRouter(tags=["routing"])

#: Errors that mean "the server can't route right now", not "your request is bad".
UNAVAILABLE_CODES = {"ROAD_NETWORK_NOT_IMPORTED", "ROAD_NETWORK_UNAVAILABLE"}
NO_HAZARD_DATA = {"code": "NO_HAZARD_DATA", "message": "No hazard data yet."}


def _http_error(exc: RoutingError) -> HTTPException:
    status = 503 if exc.code in UNAVAILABLE_CODES else 422
    return HTTPException(status_code=status, detail={"code": exc.code, "message": str(exc)})


def _route_response(route: CalculatedRoute, *, demo: bool) -> RouteResponse:
    return RouteResponse(
        id=route.id,
        mode=route.mode,
        vehicle=route.vehicle,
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
                speed_kph=edge.vehicle_speeds_kph.get(route.vehicle, edge.speed_kph),
                speed_source=edge.speed_source,
                flood_risk=edge.flood_risk.get(route.frame, 0.0) if edge.flood_risk else None,
                bridge=edge.bridge,
                access=edge.access.get(route.vehicle, "yes"),
                partial=bool(edge.provenance.get("partial")),
                osm_way_ids=list(edge.osm_way_ids),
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
            "state": "SIMULATED" if demo else "NO_HAZARD_DATA",
            "message": "Demo data, not real conditions." if demo else "No hazard data yet.",
            "evaluated_at": datetime.now(tz=UTC).isoformat(),
        },
        calculation_ms=route.calculation_ms,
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
    service = get_routing_service()
    try:
        route = await service.plan(
            RoutePoint(payload.origin.lat, payload.origin.lon),
            RoutePoint(payload.destination.lat, payload.destination.lon),
            mode or payload.mode,
            payload.frame,
            payload.vehicle,
        )
    except RoutingError as exc:
        raise _http_error(exc) from exc
    return _route_response(route, demo=service.is_demo)


@router.post("/routes/plan", response_model=RouteResponse)
async def plan_route(payload: RoutePlanRequest) -> RouteResponse:
    return await _plan(payload)


@router.post("/routes/compare", response_model=RouteComparisonResponse)
async def compare_routes(payload: RoutePlanRequest) -> RouteComparisonResponse:
    service = get_routing_service()
    try:
        fastest, safest, comparison = await service.compare(
            RoutePoint(payload.origin.lat, payload.origin.lon),
            RoutePoint(payload.destination.lat, payload.destination.lon),
            payload.frame,
            payload.vehicle,
        )
    except RoutingError as exc:
        raise _http_error(exc) from exc
    return RouteComparisonResponse(
        fastest=_route_response(fastest, demo=service.is_demo),
        safest=_route_response(safest, demo=service.is_demo),
        comparison=comparison,
    )


@router.post("/routes/reroute", response_model=RerouteResponse)
async def reroute(payload: RerouteRequest) -> RerouteResponse:
    service = get_routing_service()
    if payload.route_id not in service.routes:
        raise HTTPException(status_code=404, detail="Route not found")
    try:
        route, affected, message = await service.reroute(payload.route_id)
    except RoutingError as exc:
        raise _http_error(exc) from exc
    return RerouteResponse(
        affected=affected, message=message, route=_route_response(route, demo=service.is_demo)
    )


@router.get("/routes/{route_id}", response_model=RouteResponse)
async def get_route(route_id: str) -> RouteResponse:
    service = get_routing_service()
    route = service.routes.get(route_id)
    if route is None:
        raise HTTPException(status_code=404, detail="Route not found")
    return _route_response(route, demo=service.is_demo)


@router.get("/routing/evidence", response_model=list[RoadEvidenceResponse])
async def list_road_evidence() -> list[RoadEvidenceResponse]:
    return [_evidence_response(record) for record in get_routing_service().active_evidence()]


@router.post("/routing/evidence", response_model=RoadEvidenceResponse, status_code=201)
async def submit_road_evidence(payload: RoadEvidenceCreate) -> RoadEvidenceResponse:
    service = get_routing_service()
    try:
        network = await service.network()
    except RoutingError as exc:
        raise _http_error(exc) from exc
    if not network.segment_exists(payload.road_segment_id):
        raise HTTPException(status_code=422, detail="Unknown road segment")
    # No login exists on this endpoint, so every report is an anonymous citizen
    # report and stays PENDING. It never closes a road.
    record = service.submit_evidence(
        segment_id=payload.road_segment_id,
        condition=payload.condition,
        source_type=RoadEvidenceSource.CITIZEN_REPORT,
        confidence=None,
        notes=payload.notes,
        media_reference=payload.media_reference,
    )
    return _evidence_response(record)


@router.post("/routes/demo/scenario", response_model=RoadEvidenceResponse | None)
async def activate_demo_scenario(payload: DemoScenarioRequest) -> RoadEvidenceResponse | None:
    service = get_routing_service()
    if not service.is_demo:
        raise HTTPException(status_code=404, detail="Demo scenarios are disabled")
    record = service.activate_demo_scenario(payload.scenario)
    return _evidence_response(record) if record else None


def _network_status(service: RoutingService, network: Any) -> dict[str, Any]:
    info = network.info
    return {
        "mode": "demo" if service.is_demo else "live",
        "topology_source": info.source,
        "import_version": info.import_version,
        "osm_base": info.osm_base.isoformat() if info.osm_base else None,
        "imported_at": info.imported_at.isoformat() if info.imported_at else None,
        "attribution": info.attribution,
        "hazard_data": "SIMULATED" if service.is_demo else "NONE",
        **network.stats(),
    }


@router.get("/routing/network")
async def routing_network() -> dict[str, Any]:
    """What map the router is using: source, import version, size and bounds."""
    service = get_routing_service()
    try:
        network = await service.network()
    except RoutingError as exc:
        raise _http_error(exc) from exc
    return _network_status(service, network)


@router.get("/routing/context")
async def routing_context() -> dict[str, Any]:
    """Map context for the route page. Live mode never sends the road network."""
    service = get_routing_service()
    try:
        network = await service.network()
    except RoutingError as exc:
        raise _http_error(exc) from exc
    if not service.is_demo:
        return {**_network_status(service, network), "presets": [], "roads": None}
    return {
        **_network_status(service, network),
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
                        "risk": (edge.flood_risk or {}).get("NOW", 0.0),
                        "source": "SIMULATED_DEMO",
                    },
                    "geometry": {"type": "LineString", "coordinates": edge.coords},
                }
                for edge in network.edges
            ],
        },
        "disclaimer": (
            "Demo topology follows real place coordinates but is not an authoritative OSM extract."
        ),
    }


@router.get("/risk/frames")
async def list_risk_frames() -> dict[str, Any]:
    if not get_routing_service().is_demo:
        raise HTTPException(status_code=404, detail=NO_HAZARD_DATA)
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
    if not get_routing_service().is_demo:
        raise HTTPException(status_code=404, detail=NO_HAZARD_DATA)
    if frame.upper() not in FRAMES:
        raise HTTPException(status_code=422, detail="Unsupported nowcast frame")
    return build_demo_grid(frame.upper())
