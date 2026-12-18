"""Routing, road-evidence and (demo-only) flood nowcast API routes.

In live mode (the default) routes come from the imported OpenStreetMap network
and no flood risk is shown, because there is no hazard data yet. The demo
fixture and its simulated risk grid exist only when ``routing_demo_mode`` is on.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from app.application.road_update_schemas import (
    PositionRequest,
    ProposalAnswer,
    ProposalResponse,
    TripStatus,
)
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
from app.domain.enums import EvidenceStatus, RoadEvidenceSource, RoutingMode
from app.evidence.trust import EvidenceKind
from app.routing.demo import DEMO_LOCATIONS
from app.routing.engine import RoutingError
from app.routing.live import Trip
from app.routing.risk import FRAMES, build_demo_grid
from app.routing.service import RoutingService, get_routing_service
from app.routing.types import CalculatedRoute, EvidenceRecord, RoutePoint
from app.security.auth import get_optional_principal
from app.security.rbac import Principal

router = APIRouter(tags=["routing"])

#: Errors that mean "the server can't route right now", not "your request is bad".
UNAVAILABLE_CODES = {
    "TRIP_STORE_UNAVAILABLE",
    "TRIP_BUSY",
    "ROAD_NETWORK_NOT_IMPORTED",
    "ROAD_NETWORK_UNAVAILABLE",
    "ROAD_UPDATES_UNAVAILABLE",
}
GONE = '{"detail": "Trip not found. Plan the route again."}'
NO_HAZARD_DATA = {"code": "NO_HAZARD_DATA", "message": "No hazard data yet."}


def _http_error(exc: RoutingError) -> HTTPException:
    status = 503 if exc.code in UNAVAILABLE_CODES else 422
    detail: dict[str, Any] = {"code": exc.code, "message": str(exc)}
    details = {k: v for k, v in exc.details.items() if not k.startswith("_")}
    if details:
        detail["details"] = details
    return HTTPException(status_code=status, detail=detail)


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
        depart_at=route.depart_at,
        arrive_at=(
            route.depart_at + timedelta(seconds=route.duration_seconds) if route.depart_at else None
        ),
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
            payload.depart_at,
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
    try:
        route, affected, message = await service.reroute(payload.route_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Route not found") from exc
    except RoutingError as exc:
        raise _http_error(exc) from exc
    return RerouteResponse(
        affected=affected, message=message, route=_route_response(route, demo=service.is_demo)
    )


# ------------------------------------------------------------------ live trips


def _trip_status(service: RoutingService, trip: Trip, *, with_route: bool = False) -> TripStatus:
    now = datetime.now(tz=UTC)
    progress = trip.progress_s(now)
    proposal = trip.proposal
    return TripStatus(
        trip_id=trip.id,
        revision=trip.revision,
        state=trip.state,
        route_id=trip.route.id,
        progress_s=round(progress, 1),
        remaining_s=round(trip.route.duration_seconds - progress, 1),
        eta=trip.eta(now),
        blockage=trip.blockage.as_dict() if trip.blockage else None,
        proposal=None
        if proposal is None
        else ProposalResponse(
            id=proposal.id,
            kind=proposal.kind,
            message=proposal.message,
            created_at=proposal.created_at,
            blockage=proposal.blockage.as_dict() if proposal.blockage else None,
            old_eta=proposal.old_eta,
            new_eta=proposal.new_eta,
            old_remaining_s=proposal.old_remaining_s,
            new_remaining_s=proposal.new_remaining_s,
            saving_s=(
                proposal.old_remaining_s - proposal.new_remaining_s
                if proposal.old_remaining_s is not None and proposal.new_remaining_s is not None
                else None
            ),
            retry_after=proposal.retry_after,
            route=_route_response(proposal.route, demo=service.is_demo) if proposal.route else None,
        ),
        checked_at=trip.checked_at,
        check_ms=round(trip.check_ms, 1),
        route=_route_response(trip.route, demo=service.is_demo) if with_route else None,
    )


async def _open_trip(trip_id: str) -> tuple[RoutingService, Trip]:
    service = get_routing_service()
    try:
        trip = await service.live.get(trip_id)
        if trip is None:
            route = await service.get_route(trip_id)
            if route is None:
                raise HTTPException(status_code=404, detail="Trip not found. Plan the route again.")
            trip = await service.live.open(route)
            trip = await service.live.check(trip, force=True)
        else:
            await service.trips.touch(trip.id)
    except RoutingError as exc:
        raise _http_error(exc) from exc
    return service, trip


def _gone() -> HTTPException:
    return HTTPException(status_code=404, detail="Trip not found. Plan the route again.")


@router.get("/routes/{trip_id}/live", response_model=TripStatus)
async def trip_status(trip_id: str) -> TripStatus:
    """Polling fallback for the event stream."""
    service, trip = await _open_trip(trip_id)
    try:
        board = await service.conditions()
        if trip.checked_version != board.version:
            trip = await service.live.check(trip)
    except KeyError as exc:
        raise _gone() from exc
    except RoutingError as exc:
        raise _http_error(exc) from exc
    return _trip_status(service, trip)


@router.get("/routes/{trip_id}/events")
async def trip_events(trip_id: str, request: Request) -> StreamingResponse:
    """Server-Sent Events: a ``status`` event now and whenever the trip changes.

    Changes reach every API worker through the trip store, so the worker that
    made a change needn't be the one holding this stream.
    """
    service, trip = await _open_trip(trip_id)

    async def stream() -> AsyncIterator[str]:
        current: Trip | None = trip
        try:
            # Subscribe before the first status, so no change can slip in between.
            async with service.trips.subscribe(trip_id) as wait:
                yield "retry: 3000\n\n"
                sent = -1
                while True:
                    if current is None:
                        yield f"event: gone\ndata: {GONE}\n\n"
                        return
                    if current.revision != sent:
                        status = _trip_status(service, current)
                        data = status.model_dump_json()
                        yield f"event: status\nid: {current.revision}\ndata: {data}\n\n"
                        sent = current.revision
                    if await wait(15) is None:  # quiet for a while
                        await service.trips.touch(trip_id)
                        yield ": keep-alive\n\n"
                        if await request.is_disconnected():
                            return
                    current = await service.live.get(trip_id)
        except RoutingError:
            yield 'event: error\ndata: {"detail": "Live updates paused. Reconnecting."}\n\n'

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/routes/{trip_id}/position", response_model=TripStatus)
async def trip_position(trip_id: str, payload: PositionRequest) -> TripStatus:
    service, trip = await _open_trip(trip_id)
    try:
        trip, off_route = await service.live.report_position(
            trip, RoutePoint(payload.lat, payload.lon), datetime.now(tz=UTC)
        )
    except KeyError as exc:
        raise _gone() from exc
    except RoutingError as exc:
        raise _http_error(exc) from exc
    status = _trip_status(service, trip)
    status.off_route_m = round(off_route, 1)
    return status


def _proposal_gone(exc: KeyError) -> HTTPException:
    return HTTPException(
        409, detail={"code": "PROPOSAL_GONE", "message": "That suggestion is out of date."}
    )


@router.post("/routes/{trip_id}/accept", response_model=TripStatus)
async def trip_accept(trip_id: str, payload: ProposalAnswer) -> TripStatus:
    service, trip = await _open_trip(trip_id)
    try:
        trip = await service.live.accept(trip, payload.proposal_id)
    except KeyError as exc:
        raise _proposal_gone(exc) from exc
    except RoutingError as exc:
        raise _http_error(exc) from exc
    return _trip_status(service, trip, with_route=True)


@router.post("/routes/{trip_id}/keep", response_model=TripStatus)
async def trip_keep(trip_id: str, payload: ProposalAnswer) -> TripStatus:
    service, trip = await _open_trip(trip_id)
    try:
        trip = await service.live.keep(trip, payload.proposal_id)
    except KeyError as exc:
        raise _proposal_gone(exc) from exc
    except RoutingError as exc:
        raise _http_error(exc) from exc
    return _trip_status(service, trip)


@router.get("/routes/{route_id}", response_model=RouteResponse)
async def get_route(route_id: str) -> RouteResponse:
    service = get_routing_service()
    try:
        route = await service.get_route(route_id)
    except RoutingError as exc:
        raise _http_error(exc) from exc
    if route is None:
        raise HTTPException(status_code=404, detail="Route not found")
    return _route_response(route, demo=service.is_demo)


@router.get("/routing/evidence", response_model=list[RoadEvidenceResponse])
async def list_road_evidence() -> list[RoadEvidenceResponse]:
    return [_evidence_response(record) for record in get_routing_service().active_evidence()]


@router.post("/routing/evidence", response_model=RoadEvidenceResponse, status_code=201)
async def submit_road_evidence(
    payload: RoadEvidenceCreate,
    principal: Principal | None = Depends(get_optional_principal),  # noqa: B008
) -> RoadEvidenceResponse:
    service = get_routing_service()
    try:
        network = await service.network()
    except RoutingError as exc:
        raise _http_error(exc) from exc
    if not network.segment_exists(payload.road_segment_id):
        raise HTTPException(status_code=422, detail="Unknown road segment")
    if service.road_evidence is not None:
        # The trust rules decide what the report does. Its trust comes from the
        # login (anonymous without one), never from the body, and one report
        # alone never closes a road.
        item, _ = await service.road_evidence.submit_report(
            principal=principal,
            stretch_id=payload.road_segment_id,
            condition=payload.condition,
            notes=payload.notes,
            media_reference=payload.media_reference,
        )
        rules = service.road_evidence.rules
        return RoadEvidenceResponse(
            id=item.id,
            source_type=RoadEvidenceSource.CITIZEN_REPORT,
            road_segment_id=item.stretch_id,
            condition=item.condition,
            confidence=None,
            verification_status=EvidenceStatus.PENDING,
            observed_at=item.observed_at,
            expires_at=item.observed_at + rules.max_age[EvidenceKind.CITIZEN_REPORT],
            provenance={"trust": item.trust.value, "rules": "road-evidence"},
            media_reference=payload.media_reference,
            notes=payload.notes,
        )
    # Demo mode keeps the in-memory evidence. A report stays PENDING and never
    # closes a road.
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
