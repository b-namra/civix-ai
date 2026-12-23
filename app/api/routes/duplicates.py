"""Official-only review of possible duplicate incidents."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable
from typing import Any, TypeVar
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.core_models import AuditLog
from app.domain.models import Incident, Observation
from app.infrastructure.database import get_db
from app.security import ward_scope
from app.security.auth import require_permission
from app.security.rbac import Permission, Principal
from app.services import duplicate_review

router = APIRouter(prefix="/duplicates", tags=["duplicate-review"])

_official = require_permission(Permission.VERIFY_INCIDENT)


class DecisionCommand(BaseModel):
    reason: str = Field(min_length=4, max_length=4000)


class MergeCommand(DecisionCommand):
    target_incident_id: UUID


T = TypeVar("T")


async def _commit(session: AsyncSession, action: Awaitable[T]) -> T:
    try:
        result = await action
    except duplicate_review.ReviewError as exc:
        await session.rollback()
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    await session.commit()
    return result


@router.get("")
async def list_duplicates(
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(_official),
) -> list[dict[str, Any]]:
    items = await _commit(session, duplicate_review.list_possible_duplicates(session, principal))
    if not principal.ward_ids:
        return items
    # A ward-limited account sees pairs only within its wards.
    ids = {uuid.UUID(i["id"]) for i in items} | {
        uuid.UUID(c["id"]) for i in items for c in i.get("candidates", [])
    }
    inside = set(
        (
            await session.scalars(
                ward_scope.scoped(select(Incident.id).where(Incident.id.in_(ids)), principal)
            )
        ).all()
    )
    kept = []
    for item in items:
        if uuid.UUID(item["id"]) in inside:
            candidates = [c for c in item.get("candidates", []) if uuid.UUID(c["id"]) in inside]
            kept.append({**item, "candidates": candidates})
    return kept


@router.post("/{incident_id}/merge", status_code=201)
async def merge(
    incident_id: UUID,
    command: MergeCommand,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(_official),
) -> dict[str, Any]:
    """Move this incident's reports onto ``target_incident_id``."""
    await ward_scope.require_incident_ids(
        session, principal, [incident_id, command.target_incident_id]
    )
    return await _commit(
        session,
        duplicate_review.merge_incidents(
            session,
            principal,
            source_id=incident_id,
            target_id=command.target_incident_id,
            reason=command.reason,
        ),
    )


@router.post("/{incident_id}/keep-separate")
async def keep_separate(
    incident_id: UUID,
    command: DecisionCommand,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(_official),
) -> dict[str, Any]:
    await ward_scope.require_incident_ids(session, principal, [incident_id])
    return await _commit(
        session,
        duplicate_review.keep_separate(
            session, principal, incident_id=incident_id, reason=command.reason
        ),
    )


@router.post("/merges/{merge_id}/undo")
async def undo(
    merge_id: UUID,
    command: DecisionCommand,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(_official),
) -> dict[str, Any]:
    if principal.ward_ids:
        entry = await session.get(AuditLog, merge_id)
        snapshot = (entry.previous_value or {}) if entry is not None else {}
        ids = [snapshot.get("source_id"), snapshot.get("target_id")]
        await ward_scope.require_incident_ids(
            session, principal, [uuid.UUID(str(i)) for i in ids if i]
        )
    return await _commit(
        session,
        duplicate_review.undo_merge(session, principal, merge_id=merge_id, reason=command.reason),
    )


@router.post("/observations/{observation_id}/split", status_code=201)
async def split(
    observation_id: UUID,
    command: DecisionCommand,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(_official),
) -> dict[str, Any]:
    """Undo an automatic merge: this report becomes an incident of its own."""
    if principal.ward_ids:
        incident_id = await session.scalar(
            select(Observation.incident_id).where(Observation.id == observation_id)
        )
        await ward_scope.require_incident_ids(
            session, principal, [incident_id] if incident_id else []
        )
    return await _commit(
        session,
        duplicate_review.split_observation(
            session, principal, observation_id=observation_id, reason=command.reason
        ),
    )
