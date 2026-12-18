"""Road evidence: reports, the trust verdicts, their history, and replay.

* ``POST /road-evidence/reports`` takes a person's report. Signing in is
  optional; the trust level comes from the login, never from the body, so an
  anonymous request can never create official-level evidence.
* ``GET /road-evidence/status`` is the public picture: a status, a confidence
  and plain reasons per stretch. Evidence ids and who sent what stay private.
* ``GET /official/road-evidence/{stretch_id}/history`` shows officials every
  stored verdict with its reasons and the evidence behind it.
* ``POST /replay`` plays a list of timed events (closures, reports, photo
  results, rainfall) through the same rules, in memory only.

Photo-model results have no public endpoint: the report pipeline calls
``RoadEvidenceService.submit_photo_result`` directly.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from app.application.evidence_schemas import (
    AssessmentView,
    EvidenceView,
    ReasonView,
    ReplayChange,
    ReplayFrame,
    ReplayRequest,
    ReplayResponse,
    RoadReportCreate,
    RoadReportResponse,
)
from app.evidence.replay import NOTICE, ReplayError, replay, to_events
from app.evidence.risk_table import StretchRisk
from app.evidence.service import RoadEvidenceService
from app.evidence.trust import DEFAULT_RULES
from app.routing.engine import RoutingError
from app.routing.service import RoutingService, get_routing_service
from app.security.auth import get_optional_principal, require_permission
from app.security.rbac import Permission, Principal

router = APIRouter(tags=["road-evidence"])

NOT_RUNNING = {
    "code": "ROAD_EVIDENCE_UNAVAILABLE",
    "message": "Road evidence isn't running on this server.",
}


def _evidence_service(service: RoutingService) -> RoadEvidenceService:
    if service.road_evidence is None:
        raise HTTPException(status_code=503, detail=NOT_RUNNING)
    return service.road_evidence


async def _network(service: RoutingService) -> Any:
    try:
        return await service.network()
    except RoutingError as exc:
        status = 503 if exc.code.startswith("ROAD_NETWORK") else 422
        raise HTTPException(
            status_code=status, detail={"code": exc.code, "message": str(exc)}
        ) from exc


@router.post("/road-evidence/reports", response_model=RoadReportResponse, status_code=201)
async def submit_report(
    payload: RoadReportCreate,
    principal: Principal | None = Depends(get_optional_principal),  # noqa: B008
) -> RoadReportResponse:
    service = get_routing_service()
    evidence = _evidence_service(service)
    network = await _network(service)
    if not network.segment_exists(payload.stretch_id):
        raise HTTPException(
            status_code=422, detail={"code": "UNKNOWN_STRETCH", "message": "Unknown road stretch."}
        )
    item, verdict = await evidence.submit_report(
        principal=principal,
        stretch_id=payload.stretch_id,
        condition=payload.condition,
        notes=payload.notes,
        media_reference=payload.media_reference,
    )
    return RoadReportResponse(evidence=EvidenceView.of(item), assessment=AssessmentView.of(verdict))


@router.get("/road-evidence/status", response_model=list[AssessmentView])
async def list_status() -> list[AssessmentView]:
    evidence = _evidence_service(get_routing_service())
    verdicts = await evidence.current()
    return [AssessmentView.of(item) for _, item in sorted(verdicts.items())]


@router.get("/road-evidence/status/{stretch_id}", response_model=AssessmentView)
async def stretch_status(stretch_id: str) -> AssessmentView:
    service = get_routing_service()
    evidence = _evidence_service(service)
    network = await _network(service)
    if not network.segment_exists(stretch_id):
        raise HTTPException(
            status_code=404, detail={"code": "UNKNOWN_STRETCH", "message": "Unknown road stretch."}
        )
    return AssessmentView.of(await evidence.reassess(stretch_id))


@router.get("/official/road-evidence/{stretch_id}/history")
async def stretch_history(
    stretch_id: str,
    limit: int = Query(default=50, ge=1, le=500),
    _principal: Principal = Depends(  # noqa: B008
        require_permission(Permission.VIEW_INTERNAL_OBSERVATIONS)
    ),
) -> dict[str, Any]:
    evidence = _evidence_service(get_routing_service())
    return {"stretch_id": stretch_id, "assessments": await evidence.history(stretch_id, limit)}


# ---------------------------------------------------------------------- replay


async def _replay_risks(payload: ReplayRequest, service: RoutingService) -> dict[str, StretchRisk]:
    if payload.risk_rows is not None:
        return {
            row.road_stretch_id: StretchRisk(
                row.road_stretch_id, row.risk, row.confidence, row.assessed, "replay"
            )
            for row in payload.risk_rows
        }
    if service.road_evidence is None:
        return {}
    return await service.road_evidence.risk_table.load()


@router.post("/replay", response_model=ReplayResponse)
@router.post("/road-evidence/replay", response_model=ReplayResponse, include_in_schema=False)
async def run_replay(payload: ReplayRequest) -> ReplayResponse:
    service = get_routing_service()
    risks = await _replay_risks(payload, service)
    try:
        frames = replay(
            to_events(payload.events),
            risks=risks,
            step=timedelta(minutes=payload.step_minutes) if payload.step_minutes else None,
            until=payload.until,
            rules=service.road_evidence.rules if service.road_evidence else DEFAULT_RULES,
        )
    except ReplayError as exc:
        raise HTTPException(
            status_code=422, detail={"code": "BAD_REPLAY", "message": str(exc)}
        ) from exc

    network = None
    if payload.include_geometry:
        network = await _network(service)

    def change_view(change: Any) -> ReplayChange:
        road_name = geometry = None
        if network is not None:
            index = network.stretch_index.get(change.stretch_id)
            if index is not None:
                road_name = network.road_name(index)
                geometry = {
                    "type": "LineString",
                    "coordinates": [list(point) for point in network.stretches[index].coords],
                }
        return ReplayChange(
            stretch_id=change.stretch_id,
            status=change.now.status.value,
            confidence=change.now.confidence,
            previous_status=change.previous_status.value,
            reasons=[ReasonView(code=r.code, message=r.message) for r in change.now.reasons],
            road_name=road_name,
            geometry=geometry,
        )

    views = [
        ReplayFrame(
            at=frame.at,
            events=frame.events,
            rainfall_mm_per_hour=frame.rainfall_mm_per_hour,
            counts=frame.counts,
            changes=[change_view(change) for change in frame.changes],
        )
        for frame in frames
    ]
    events = sorted(event.at for event in payload.events)
    return ReplayResponse(
        title=payload.title,
        notice=NOTICE,
        started_at=events[0],
        ended_at=max(events[-1], payload.until or events[-1]),
        frames=views,
    )
