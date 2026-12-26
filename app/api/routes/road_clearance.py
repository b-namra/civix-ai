"""Staff mark a road clear, and see the evidence behind a road's status.

* ``POST /official/road-clearances``: staff checked one or more stretches and found
  them clear. Until the expiry, reports from before the check and the risk table are
  set aside, so the road reads OPEN and routing drops the reported slowdown. Reports
  made after the check still count. An official closure or restriction still wins,
  so a stretch under one is refused (end the closure instead).
* ``GET /official/road-clearances``, ``POST /official/road-clearances/{id}/end``.
* ``GET /official/roads/{stretch_id}/evidence``: the verdict and each report behind
  it, with its weight and whether it counted. Reporters are never identified.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.core_models import AuditLog
from app.infrastructure.database import get_db
from app.roadevidence.models import RoadClearance
from app.roadevidence.store import PHOTO_MODEL
from app.routing.engine import RoutingError
from app.routing.service import get_routing_service
from app.security.auth import require_permission
from app.security.rbac import Permission, Principal

router = APIRouter(tags=["road-clearances"])

manager = require_permission(Permission.MANAGE_ROAD_UPDATES)
viewer = require_permission(Permission.VIEW_INTERNAL_OBSERVATIONS)
MAX_STRETCHES = 20


class ClearanceCreate(BaseModel):
    stretch_ids: list[str] = Field(min_length=1, max_length=MAX_STRETCHES)
    reason: str = Field(min_length=5, max_length=500)
    #: How long it lasts, in hours (at most 72). Or give ``expires_at``.
    hours: float | None = Field(default=None, gt=0, le=72)
    expires_at: datetime | None = None
    #: When staff checked; defaults to now, at most 2 hours ago.
    checked_at: datetime | None = None

    @model_validator(mode="after")
    def _one_expiry(self) -> ClearanceCreate:
        if (self.hours is None) == (self.expires_at is None):
            raise ValueError("Give hours or expires_at")
        return self


class ClearanceEnd(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


def _view(row: RoadClearance, now: datetime) -> dict[str, Any]:
    active = row.ended_at is None and row.checked_at <= now < row.expires_at
    return {
        "id": str(row.id),
        "road_stretch_id": row.road_stretch_id,
        "reason": row.reason,
        "checked_at": row.checked_at,
        "expires_at": row.expires_at,
        "ended_at": row.ended_at,
        "end_reason": row.end_reason,
        "active": active,
        "created_at": row.created_at,
    }


def _verdict(result: Any) -> dict[str, Any]:
    return {
        "status": result.status.value,
        "confidence": round(result.confidence, 4),
        "reasons": result.reasons_as_dicts(),
    }


async def _known(stretch_ids: list[str]) -> None:
    service = get_routing_service()
    try:
        network = await service.network()
    except RoutingError as exc:
        raise HTTPException(
            status_code=503, detail={"code": exc.code, "message": str(exc)}
        ) from exc
    unknown = [s for s in stretch_ids if not network.segment_exists(s)]
    if unknown:
        raise HTTPException(
            status_code=404, detail={"code": "UNKNOWN_STRETCH", "stretch_ids": unknown}
        )
    await service.conditions()  # official updates are loaded for the verdict


@router.post("/official/road-clearances", status_code=201)
async def create_clearance(
    payload: ClearanceCreate,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(manager),
) -> dict[str, Any]:
    now = datetime.now(UTC)
    stretch_ids = list(dict.fromkeys(payload.stretch_ids))
    board = get_routing_service().evidence_board
    checked = payload.checked_at or now
    if checked > now + timedelta(minutes=1) or checked < now - timedelta(hours=2):
        raise HTTPException(status_code=422, detail="checked_at must be within the last 2 hours")
    expires = payload.expires_at or checked + timedelta(hours=payload.hours or 0)
    if expires <= now or expires - checked > board.params.clearance_max:
        raise HTTPException(
            status_code=422, detail="The expiry must be in the future and at most 72 hours away"
        )
    reason = payload.reason.strip()
    if len(reason) < 5:
        raise HTTPException(status_code=422, detail="Give the reason in a few words")
    await _known(stretch_ids)
    official = {s: board.official_facts(s, now) for s in stretch_ids}
    held = [s for s, facts in official.items() if facts]
    if held:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "OFFICIAL_UPDATE_APPLIES",
                "message": "An official update applies here; end or edit it instead.",
                "stretch_ids": held,
            },
        )
    before = {s: await board.assess(s, store=False) for s in stretch_ids}
    rows = []
    for stretch_id in stretch_ids:
        row = RoadClearance(
            id=uuid.uuid4(),
            municipality_id=principal.municipality_id,
            road_stretch_id=stretch_id,
            reason=reason,
            checked_at=checked,
            expires_at=expires,
            created_by=principal.user_id,
        )
        session.add(row)
        session.add(
            AuditLog(
                actor_user_id=principal.user_id,
                municipality_id=principal.municipality_id,
                action="road.clearance.create",
                resource_type="road_stretch",
                resource_id=stretch_id,
                previous_value={"status": before[stretch_id].status.value},
                new_value={
                    "clearance_id": str(row.id),
                    "checked_at": checked.isoformat(),
                    "expires_at": expires.isoformat(),
                },
                reason=reason,
            )
        )
        rows.append(row)
    await session.commit()
    results = []
    for row in rows:
        after = await board.assess(row.road_stretch_id)
        results.append(
            {
                "clearance": _view(row, now),
                "before": _verdict(before[row.road_stretch_id]),
                "after": _verdict(after),
            }
        )
    await board.changed()
    return {"clearances": results}


@router.get("/official/road-clearances")
async def list_clearances(
    active_only: bool = True,
    stretch_id: str | None = Query(default=None, max_length=128),
    limit: int = Query(default=100, ge=1, le=500),
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(viewer),
) -> list[dict[str, Any]]:
    now = datetime.now(UTC)
    query = select(RoadClearance).order_by(RoadClearance.created_at.desc()).limit(limit)
    if principal.municipality_id is not None:
        query = query.where(RoadClearance.municipality_id == principal.municipality_id)
    if stretch_id:
        query = query.where(RoadClearance.road_stretch_id == stretch_id)
    if active_only:
        query = query.where(RoadClearance.ended_at.is_(None), RoadClearance.expires_at > now)
    return [_view(row, now) for row in (await session.scalars(query)).all()]


@router.post("/official/road-clearances/{clearance_id}/end")
async def end_clearance(
    clearance_id: uuid.UUID,
    payload: ClearanceEnd,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(manager),
) -> dict[str, Any]:
    now = datetime.now(UTC)
    row = await session.get(RoadClearance, clearance_id)
    if row is None or (
        principal.municipality_id is not None and row.municipality_id != principal.municipality_id
    ):
        raise HTTPException(status_code=404, detail="Clearance not found")
    if row.ended_at is not None or row.expires_at <= now:
        raise HTTPException(status_code=409, detail="This clearance has already ended")
    row.ended_at, row.ended_by, row.end_reason = now, principal.user_id, payload.reason
    session.add(
        AuditLog(
            actor_user_id=principal.user_id,
            municipality_id=principal.municipality_id,
            action="road.clearance.end",
            resource_type="road_stretch",
            resource_id=row.road_stretch_id,
            previous_value={"clearance_id": str(row.id)},
            new_value={"ended_at": now.isoformat()},
            reason=payload.reason,
        )
    )
    await session.commit()
    board = get_routing_service().evidence_board
    after = await board.assess(row.road_stretch_id)
    await board.changed()
    return {"clearance": _view(row, now), "after": _verdict(after)}


@router.get("/official/roads/{stretch_id}/evidence")
async def road_evidence(
    stretch_id: str,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(viewer),
) -> dict[str, Any]:
    await _known([stretch_id])
    board = get_routing_service().evidence_board
    now = datetime.now(UTC)
    result = await board.assess(stretch_id, store=False)
    cleared = await board.clearances.active(stretch_id, now)
    items = await board.repository.items_since(stretch_id, now - board.params.max_age)
    counted = {r.ref: r for r in result.reasons if r.ref and r.weight > 0}
    newest: dict[str, datetime] = {}
    for item in items:
        if item.reporter and item.kind != PHOTO_MODEL:
            newest[item.reporter] = max(
                newest.get(item.reporter, item.observed_at), item.observed_at
            )
    rows = []
    for item in sorted(items, key=lambda i: i.observed_at, reverse=True):
        reason = counted.get(item.id)
        before_check = cleared is not None and item.observed_at <= cleared.checked_at
        if reason is not None:
            why_not = None
        elif before_check:
            why_not = "BEFORE_STAFF_CHECK"
        elif result.inputs.get("official"):
            why_not = "OFFICIAL_UPDATE_DECIDES"
        elif item.kind != PHOTO_MODEL and item.reporter is None:
            why_not = "NOT_SIGNED_IN"
        elif item.reporter and newest.get(item.reporter) != item.observed_at:
            why_not = "NEWER_REPORT_FROM_SAME_ACCOUNT"
        else:
            why_not = "SAME_SOURCE_OR_TOO_WEAK"
        account_days = (
            int((item.observed_at - item.reporter_since).total_seconds() // 86400)
            if item.reporter_since
            else None
        )
        rows.append(
            {
                "id": item.id,
                "kind": item.kind,
                "condition": item.condition.value,
                "observed_at": item.observed_at,
                "age_minutes": round((now - item.observed_at).total_seconds() / 60, 1),
                "signed_in": item.reporter is not None,
                "account_age_days": account_days,
                "photo_confidence": item.confidence,
                "has_photo": bool(item.media_reference),
                "observation_id": item.observation_id,
                "counted": reason is not None,
                "weight": round(reason.weight, 4) if reason else 0.0,
                "reason_code": reason.code if reason else None,
                "not_counted_because": why_not,
            }
        )
    clearance_row = None
    if cleared is not None:
        clearance_row = await session.get(RoadClearance, uuid.UUID(cleared.clearance_id))
    return {
        "road_stretch_id": stretch_id,
        "computed_at": result.computed_at,
        "verdict": _verdict(result),
        "inputs": result.inputs,
        "official_updates": [
            {"update_id": f.update_id, "kind": f.kind, "cause": f.cause, "blocked": f.blocked}
            for f in board.official_facts(stretch_id, now)
        ],
        "clearance": _view(clearance_row, now) if clearance_row else None,
        "items": rows,
        "window_hours": board.params.max_age.total_seconds() / 3600,
    }


__all__ = ["router"]
