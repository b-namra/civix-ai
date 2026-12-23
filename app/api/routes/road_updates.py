"""Official road updates (sign-in required) and the public list of them."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.routing import UNAVAILABLE_CODES
from app.application.road_update_schemas import (
    PublicRoadUpdate,
    RoadUpdateCreate,
    RoadUpdateEdit,
    RoadUpdateEnd,
    RoadUpdateExtend,
    RoadUpdateResponse,
    SegmentIn,
    SelectRequest,
    SelectResponse,
)
from app.domain.enums import RoadUpdateStatus
from app.infrastructure.database import get_db
from app.routing.engine import RoutingError
from app.routing.network import RoadNetwork
from app.routing.road_updates import (
    Draft,
    OfficialUpdate,
    RoadUpdateError,
    RoadUpdateStore,
    Segment,
    selected_length_m,
)
from app.routing.service import RoutingService, get_routing_service
from app.routing.types import RoutePoint
from app.security.rbac import Permission
from app.security.sessions import OfficialIdentity, require_official

router = APIRouter(tags=["road-updates"])
manage = require_official(Permission.MANAGE_ROAD_UPDATES)


def _error(exc: RoadUpdateError | RoutingError) -> HTTPException:
    if isinstance(exc, RoadUpdateError):
        return HTTPException(exc.status, detail={"code": exc.code, "message": str(exc)})
    status = 503 if exc.code in UNAVAILABLE_CODES else 422
    return HTTPException(status, detail={"code": exc.code, "message": str(exc)})


async def _context() -> tuple[RoutingService, RoadUpdateStore, RoadNetwork]:
    service = get_routing_service()
    if service.updates is None:
        raise HTTPException(
            404,
            detail={"code": "DEMO_MODE", "message": "Road updates need live mode, not the demo."},
        )
    try:
        network = await service.network()
    except RoutingError as exc:
        raise _error(exc) from exc
    return service, service.updates, network


def _segments(items: list[SegmentIn]) -> list[Segment]:
    return [Segment(item.stretch_id, item.direction, item.from_m, item.to_m) for item in items]


def _official_view(
    update: OfficialUpdate, network: RoadNetwork, created: str | None, updated: str | None
) -> RoadUpdateResponse:
    return RoadUpdateResponse(
        id=update.id,
        municipality_id=update.municipality_id,
        kind=update.kind,
        cause=update.cause,
        status=update.status(),
        segments=[
            SegmentIn(stretch_id=s.stretch_id, direction=s.direction, from_m=s.from_m, to_m=s.to_m)
            for s in update.segments
        ],
        allowed_vehicles=sorted(update.allowed_vehicles),
        slowdown_factor=update.slowdown_factor,
        starts_at=update.starts_at,
        expected_end_at=update.expected_end_at,
        ended_at=update.ended_at,
        note=update.note,
        road_names=list(update.road_names),
        geometry=update.geometry,
        created_by=created,
        updated_by=updated,
        created_at=update.created_at,
        updated_at=update.updated_at,
        version=update.version,
        on_current_map=all(s.stretch_id in network.stretch_index for s in update.segments),
        length_m=round(
            selected_length_m(
                [s for s in update.segments if s.stretch_id in network.stretch_index], network
            ),
            1,
        ),
        reminder_due=(
            update.expected_end_at is None
            and update.ended_at is None
            and update.status() == RoadUpdateStatus.ACTIVE
            and datetime.now(tz=UTC) - update.starts_at > timedelta(hours=24)
        ),
    )


# ------------------------------------------------------------------ officials


@router.post("/official/road-updates/select", response_model=SelectResponse)
async def select_stretches(
    payload: SelectRequest,
    _identity: OfficialIdentity = Depends(manage),  # noqa: B008
) -> SelectResponse:
    """Preview exactly which stretches (and directions) a click or two would select."""
    *_, network = await _context()
    picked: list[tuple[int, bool | None]]
    try:
        if payload.span and payload.start is not None and payload.end is not None:
            found = network.select_span(
                RoutePoint(payload.start.lat, payload.start.lon),
                RoutePoint(payload.end.lat, payload.end.lon),
                alternative=payload.alternative,
                length_m=payload.length_m,
            )
            return SelectResponse(
                stretches=found["segments"],
                total_length_m=found["length_m"],
                note="Only the part between the two points is selected.",
                detail={k: v for k, v in found.items() if k != "segments"},
            )
        if payload.point is not None:
            snap = network.snap_any(RoutePoint(payload.point.lat, payload.point.lon))
            picked = [(snap.stretch, None)]
        elif payload.start is not None and payload.end is not None:
            path = network.path_between(
                RoutePoint(payload.start.lat, payload.start.lon),
                RoutePoint(payload.end.lat, payload.end.lon),
            )
            picked = [(index, forward) for index, forward in path]
        else:
            raise HTTPException(
                422,
                detail={"code": "BAD_SELECTION", "message": "Send a point, or a start and end."},
            )
    except RoutingError as exc:
        raise _error(exc) from exc
    stretches = [network.stretch_summary(index, forward) for index, forward in picked]
    return SelectResponse(
        stretches=stretches,
        total_length_m=round(sum(item["length_m"] for item in stretches), 1),
        note="Whole stretches from junction to junction are selected.",
    )


@router.get("/official/road-updates", response_model=list[RoadUpdateResponse])
async def list_road_updates(
    identity: OfficialIdentity = Depends(manage),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> list[RoadUpdateResponse]:
    _, store, network = await _context()
    rows = await store.list_for(db, identity.principal)
    return [_official_view(update, network, created, updated) for update, created, updated in rows]


@router.post("/official/road-updates", response_model=RoadUpdateResponse, status_code=201)
async def create_road_update(
    payload: RoadUpdateCreate,
    identity: OfficialIdentity = Depends(manage),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> RoadUpdateResponse:
    _, store, network = await _context()
    draft = Draft(
        kind=payload.kind,
        cause=payload.cause,
        segments=_segments(payload.segments),
        allowed_vehicles=frozenset(payload.allowed_vehicles),
        slowdown_factor=payload.slowdown_factor,
        starts_at=payload.starts_at,
        expected_end_at=payload.expected_end_at,
        note=payload.note,
        confirm_long=payload.confirm_long,
    )
    try:
        update = await store.create(
            db, identity.principal, draft, network, municipality_id=payload.municipality_id
        )
    except RoadUpdateError as exc:
        await db.rollback()
        raise _error(exc) from exc
    name = identity.display_name or identity.username
    return _official_view(update, network, name, name)


@router.patch("/official/road-updates/{update_id}", response_model=RoadUpdateResponse)
async def edit_road_update(
    update_id: UUID,
    payload: RoadUpdateEdit,
    identity: OfficialIdentity = Depends(manage),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> RoadUpdateResponse:
    _, store, network = await _context()
    changes: dict[str, Any] = {
        key: value
        for key, value in payload.model_dump(exclude_unset=True).items()
        if key not in {"version", "reason"}
    }
    if "segments" in changes and payload.segments is not None:
        changes["segments"] = _segments(payload.segments)
    if "allowed_vehicles" in changes:
        changes["allowed_vehicles"] = frozenset(payload.allowed_vehicles or [])
    try:
        update = await store.edit(
            db, identity.principal, update_id, changes, network, payload.version, payload.reason
        )
    except RoadUpdateError as exc:
        await db.rollback()
        raise _error(exc) from exc
    return _official_view(update, network, None, identity.display_name or identity.username)


@router.post("/official/road-updates/{update_id}/end", response_model=RoadUpdateResponse)
async def end_road_update(
    update_id: UUID,
    payload: RoadUpdateEnd,
    identity: OfficialIdentity = Depends(manage),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> RoadUpdateResponse:
    _, store, network = await _context()
    try:
        update = await store.end_now(
            db, identity.principal, update_id, payload.version, payload.reason
        )
    except RoadUpdateError as exc:
        await db.rollback()
        raise _error(exc) from exc
    return _official_view(update, network, None, identity.display_name or identity.username)


@router.post("/official/road-updates/{update_id}/extend", response_model=RoadUpdateResponse)
async def extend_road_update(
    update_id: UUID,
    payload: RoadUpdateExtend,
    identity: OfficialIdentity = Depends(manage),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> RoadUpdateResponse:
    _, store, network = await _context()
    try:
        update = await store.extend(
            db,
            identity.principal,
            update_id,
            payload.expected_end_at,
            payload.version,
            payload.reason,
        )
    except RoadUpdateError as exc:
        await db.rollback()
        raise _error(exc) from exc
    return _official_view(update, network, None, identity.display_name or identity.username)


@router.get("/official/road-updates/{update_id}/history")
async def road_update_history(
    update_id: UUID,
    identity: OfficialIdentity = Depends(manage),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> list[dict[str, Any]]:
    _, store, _ = await _context()
    try:
        return await store.history(db, identity.principal, update_id)
    except RoadUpdateError as exc:
        raise _error(exc) from exc


# ------------------------------------------------------------------ public


@router.get("/road-updates/public", response_model=list[PublicRoadUpdate])
async def public_road_updates(planned_within_hours: float = 48.0) -> list[PublicRoadUpdate]:
    """Active updates, and planned ones starting soon. No staff names, no notes."""
    service = get_routing_service()
    if service.updates is None:
        return []
    try:
        await service.updates.ensure_fresh()
    except Exception as exc:
        raise HTTPException(
            503,
            detail={"code": "ROAD_UPDATES_UNAVAILABLE", "message": "Road updates can't be loaded."},
        ) from exc
    now = datetime.now(tz=UTC)
    horizon = now + timedelta(hours=max(0.0, min(planned_within_hours, 24 * 14)))
    result: list[PublicRoadUpdate] = []
    for update in service.updates.updates.values():
        status = update.status(now)
        if status == RoadUpdateStatus.ENDED:
            continue
        if status == RoadUpdateStatus.PLANNED and update.starts_at > horizon:
            continue
        result.append(
            PublicRoadUpdate(
                id=update.id,
                kind=update.kind,
                cause=update.cause,
                status=status,
                road_names=list(update.road_names),
                allowed_vehicles=sorted(update.allowed_vehicles),
                slowdown_factor=update.slowdown_factor,
                starts_at=update.starts_at,
                expected_end_at=update.effective_end,
                updated_at=update.updated_at,
                geometry=update.geometry,
            )
        )
    return sorted(result, key=lambda item: item.starts_at)
