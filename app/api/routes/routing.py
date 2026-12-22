"""Routing, road-evidence and (demo-only) flood nowcast API routes.

In live mode (the default) routes come from the imported OpenStreetMap network
and no flood risk is shown, because there is no hazard data yet. The demo
fixture and its simulated risk grid exist only when ``routing_demo_mode`` is on.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from app.alerts.live import get_hub, sse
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
from app.rain.ingest import ATTRIBUTION as RAIN_ATTRIBUTION
from app.rain.ingest import SOURCE as RAIN_SOURCE
from app.roadevidence.flood_prone import flood_prone_features, stretch_flood_prone
from app.roadevidence.linking import RoadLink, current_status, link_point
from app.roadevidence.reporting import (
    RateLimited,
    RateLimiter,
    RateLimiterUnavailable,
    check_report_limits,
    client_address,
    get_report_limiter,
    keyed_hash,
)
from app.roadevidence.risk_table import FileRiskSource
from app.roadevidence.rules import RAIN_HEURISTIC
from app.routing.demo import DEMO_LOCATIONS
from app.routing.engine import RoutingError
from app.routing.live import Trip
from app.routing.risk import FRAMES, build_demo_grid
from app.routing.service import RoutingService, get_routing_service
from app.routing.trip_store import TripStoreError
from app.routing.types import CalculatedRoute, EvidenceRecord, RoutePoint
from app.security.auth import optional_principal
from app.security.rbac import Principal

router = APIRouter(tags=["routing"])

#: Errors that mean "the server can't route right now", not "your request is bad".
UNAVAILABLE_CODES = {
    "ROAD_NETWORK_NOT_IMPORTED",
    "ROAD_NETWORK_UNAVAILABLE",
    "ROAD_UPDATES_UNAVAILABLE",
}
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
    if payload.route_id not in service.routes:
        raise HTTPException(status_code=404, detail="Route not found")
    try:
        route, affected, message = await service.reroute(payload.route_id)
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
            route = service.routes.get(trip_id)
            if route is None:
                raise HTTPException(status_code=404, detail="Trip not found. Plan the route again.")
            trip = await service.live.open(route)
            await _check(service, trip, force=True)
    except TripStoreError as exc:
        raise _trip_store_error(exc) from exc
    return service, trip


def _trip_store_error(exc: TripStoreError) -> HTTPException:
    return HTTPException(
        status_code=503,
        detail={
            "code": "TRIP_STORE_UNAVAILABLE",
            "message": "Live trips are temporarily unavailable.",
        },
    )


async def _check(service: RoutingService, trip: Trip, *, force: bool = False) -> None:
    try:
        await service.live.check(trip, force=force)
    except RoutingError as exc:
        raise _http_error(exc) from exc
    except TripStoreError as exc:
        raise _trip_store_error(exc) from exc


@router.get("/routes/{trip_id}/live", response_model=TripStatus)
async def trip_status(trip_id: str) -> TripStatus:
    """Polling fallback for the event stream."""
    service, trip = await _open_trip(trip_id)
    board = await service.conditions()
    if trip.checked_version != board.version:
        await _check(service, trip)
    return _trip_status(service, trip)


@router.get("/routes/{trip_id}/events")
async def trip_events(trip_id: str, request: Request) -> StreamingResponse:
    """Server-Sent Events: a ``status`` event now and whenever the trip changes.

    An ``alert`` event (see ``GET /alerts/events``) is added whenever an alert is sent
    to someone following this trip.
    """
    service, trip = await _open_trip(trip_id)
    queue = service.live.subscribe(trip_id)
    hub = get_hub()
    alerts = hub.subscribe(trip_id=trip_id)

    async def stream() -> AsyncIterator[str]:
        nonlocal trip
        try:
            yield "retry: 3000\n\n"
            while True:
                status = _trip_status(service, trip)
                yield f"event: status\nid: {trip.revision}\ndata: {status.model_dump_json()}\n\n"
                while True:
                    changed = asyncio.ensure_future(queue.get())
                    alerted = asyncio.ensure_future(alerts.get())
                    done, pending = await asyncio.wait(
                        {changed, alerted}, timeout=15, return_when=asyncio.FIRST_COMPLETED
                    )
                    for task in pending:
                        task.cancel()
                    if alerted in done:
                        alert = alerted.result()["alert"]
                        yield sse("alert", alert, alert.get("id"))
                    if changed in done:
                        break
                    if not done:
                        await service.live.store.touch(trip_id)
                        yield ": keep-alive\n\n"
                    if await request.is_disconnected():
                        return
                fresh = await service.live.get(trip_id, touch=False)
                if fresh is None:  # it expired or was removed
                    yield "event: gone\ndata: {}\n\n"
                    return
                trip = fresh
        except TripStoreError:
            yield 'event: error\ndata: {"code": "TRIP_STORE_UNAVAILABLE"}\n\n'
        finally:
            service.live.unsubscribe(trip_id, queue)
            hub.unsubscribe(alerts)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/routes/{trip_id}/position", response_model=TripStatus)
async def trip_position(trip_id: str, payload: PositionRequest) -> TripStatus:
    service, trip = await _open_trip(trip_id)
    try:
        off_route = await service.live.report_position(
            trip, RoutePoint(payload.lat, payload.lon), datetime.now(tz=UTC)
        )
    except RoutingError as exc:
        raise _http_error(exc) from exc
    status = _trip_status(service, trip)
    status.off_route_m = round(off_route, 1)
    return status


@router.post("/routes/{trip_id}/accept", response_model=TripStatus)
async def trip_accept(trip_id: str, payload: ProposalAnswer) -> TripStatus:
    service, trip = await _open_trip(trip_id)
    try:
        await service.live.accept(trip, payload.proposal_id)
    except KeyError as exc:
        raise HTTPException(
            409, detail={"code": "PROPOSAL_GONE", "message": "That suggestion is out of date."}
        ) from exc
    await _check(service, trip, force=True)
    return _trip_status(service, trip, with_route=True)


@router.post("/routes/{trip_id}/keep", response_model=TripStatus)
async def trip_keep(trip_id: str, payload: ProposalAnswer) -> TripStatus:
    service, trip = await _open_trip(trip_id)
    try:
        await service.live.keep(trip, payload.proposal_id)
    except KeyError as exc:
        raise HTTPException(
            409, detail={"code": "PROPOSAL_GONE", "message": "That suggestion is out of date."}
        ) from exc
    return _trip_status(service, trip)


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
async def submit_road_evidence(
    payload: RoadEvidenceCreate,
    request: Request,
    principal: Principal | None = Depends(optional_principal),  # noqa: B008
    limiter: RateLimiter = Depends(get_report_limiter),  # noqa: B008
    x_device_id: str | None = Header(default=None, max_length=128),
) -> RoadEvidenceResponse:
    """Report the state of a road.

    Anyone may report, but the server decides what a report is worth. A signed-in
    citizen counts as one independent voice; an anonymous request is stored and
    never counted. New accounts count for less, and one network address or device
    counts once per stretch. Reports are limited per account and per address
    (429 ``RATE_LIMITED``). No request can create official-level evidence: only
    an official's road update (``/official/road-updates``) does that.
    """
    source_key = keyed_hash(client_address(request), "address")
    device_key = keyed_hash(x_device_id, "device")
    try:
        await check_report_limits(
            limiter,
            account=str(principal.user_id) if principal else None,
            source_key=source_key,
        )
    except RateLimited as exc:
        raise HTTPException(
            status_code=429,
            detail={
                "code": "RATE_LIMITED",
                "message": "Too many reports. Try again later.",
                "scope": exc.scope,
            },
            headers={"Retry-After": str(exc.retry_after)},
        ) from exc
    except RateLimiterUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "REPORTS_UNAVAILABLE",
                "message": "Road reports are temporarily unavailable.",
            },
        ) from exc
    service = get_routing_service()
    board = service.evidence_board
    link: RoadLink | None = None
    if payload.road_segment_id is not None:
        try:
            network = await service.network()
        except RoutingError as exc:
            raise _http_error(exc) from exc
        if not network.segment_exists(payload.road_segment_id):
            raise HTTPException(status_code=422, detail="Unknown road segment")
        stretch = payload.road_segment_id
    else:
        assert payload.latitude is not None and payload.longitude is not None
        link = await link_point(service, payload.latitude, payload.longitude, board.params)
        if link.road_stretch_id is None:
            # A road report needs a road; a civic report (/observations) is kept unlinked.
            raise HTTPException(
                status_code=422,
                detail={"code": link.reason.value, "message": link.message()},
            )
        stretch = link.road_stretch_id
    item = await board.submit_citizen(
        stretch,
        payload.condition,
        reporter=str(principal.user_id) if principal else None,
        notes=payload.notes,
        media_reference=payload.media_reference,
        source_key=source_key,
        device_key=device_key,
        reporter_since=principal.account_created_at if principal else None,
    )
    return RoadEvidenceResponse(
        id=item.id,
        source_type=RoadEvidenceSource.CITIZEN_REPORT,
        road_segment_id=item.stretch_id,
        condition=item.condition,
        confidence=None,
        verification_status=EvidenceStatus.PENDING,
        observed_at=item.observed_at,
        expires_at=item.observed_at + service.evidence_board.params.max_age,
        provenance={
            "submitted_via": "Civix API",
            "verification_control": "server",
            "signed_in": principal is not None,
            "counted": principal is not None,
        },
        media_reference=item.media_reference,
        notes=item.notes,
        road_stretch_id=item.stretch_id,
        road_status=await current_status(service, item.stretch_id),
        road_link=None
        if link is None
        else {
            "reason": link.reason.value,
            "distance_m": round(link.distance_m or 0.0, 1),
            "max_m": link.max_m,
        },
    )


@router.get("/routing/rain")
async def rain_status() -> dict[str, Any]:
    """Is live rain data in use? When it is not, the risk table has no effect on routes."""
    service = get_routing_service()
    status = getattr(service.evidence_board.rain, "status", None)
    body: dict[str, Any] = {
        "source": RAIN_SOURCE,
        "attribution": RAIN_ATTRIBUTION,
        "risk_scale": RAIN_HEURISTIC,
        "available": False,
        "last_success_at": None,
        "cells": 0,
        "wet_cells": 0,
    }
    if status is not None:
        body.update(await status(datetime.now(UTC)))
    return body


@router.get("/routing/stretches/{stretch_id}/assessment")
async def stretch_assessment(
    stretch_id: str, history: int = Query(default=0, ge=0, le=50)
) -> dict[str, Any]:
    """The rules' current verdict on one road stretch, with the reasons behind it."""
    service = get_routing_service()
    try:
        network = await service.network()
    except RoutingError as exc:
        raise _http_error(exc) from exc
    if not network.segment_exists(stretch_id):
        raise HTTPException(status_code=404, detail="Unknown road stretch")
    await service.conditions()  # loads official updates so they are part of the verdict
    result = await service.evidence_board.assess(stretch_id, store=False)
    body: dict[str, Any] = {
        "road_stretch_id": stretch_id,
        "status": result.status.value,
        "confidence": round(result.confidence, 4),
        "reasons": result.reasons_as_dicts(),
        "computed_at": result.computed_at,
        #: "flood-prone (relative)" from the risk table, scaled by live rain; null when
        #: the model did not assess this stretch or the table has no row for it.
        "flood_prone": await stretch_flood_prone(service.evidence_board, stretch_id),
    }
    if history:
        body["history"] = [
            {
                "status": a.status.value,
                "confidence": round(a.confidence, 4),
                "reasons": a.reasons_as_dicts(),
                "computed_at": a.computed_at,
            }
            for a in await service.evidence_board.history(stretch_id, history)
        ]
    return body


@router.get("/routing/flood-prone")
async def flood_prone_roads(
    bbox: str = Query(description="west,south,east,north in degrees"),
    min_percentile: int = Query(default=80, ge=0, le=100),
    limit: int = Query(default=2000, ge=1, le=5000),
) -> dict[str, Any]:
    """Map layer: stretches the risk table ranks as flood-prone (relative), with the
    live rain scale. Assessed stretches only. GeoJSON LineStrings."""
    try:
        west, south, east, north = (float(x) for x in bbox.split(","))
    except ValueError as exc:
        raise HTTPException(422, detail="bbox is west,south,east,north") from exc
    if not (west < east and south < north) or (east - west) * (north - south) > 0.25:
        raise HTTPException(422, detail="bbox must be a valid box of at most 0.25 square degrees")
    service = get_routing_service()
    try:
        network = await service.network()
    except RoutingError as exc:
        raise _http_error(exc) from exc
    return await flood_prone_features(
        network,
        service.evidence_board,
        (west, south, east, north),
        min_percentile=min_percentile,
        limit=limit,
    )


@router.get("/routing/risk-table")
async def risk_table_status() -> dict[str, Any]:
    """Which risk table is loaded (from ROAD_RISK_TABLE_FILE), how big, and how old."""
    risk = get_routing_service().evidence_board.risk
    if not isinstance(risk, FileRiskSource):
        return {"loaded": False, "source": type(risk).__name__}
    try:
        status = risk.load()
    except (OSError, ValueError) as exc:
        return {"loaded": False, "source": "file", "file": risk.path.name, "error": str(exc)}
    return {"loaded": status["rows"] > 0, "source": "file", **status}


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
