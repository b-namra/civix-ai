"""Official-only review of possible duplicate incidents."""

from __future__ import annotations

from collections.abc import Awaitable
from typing import Any, TypeVar
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.database import get_db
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
    return await _commit(session, duplicate_review.list_possible_duplicates(session, principal))


@router.post("/{incident_id}/merge", status_code=201)
async def merge(
    incident_id: UUID,
    command: MergeCommand,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(_official),
) -> dict[str, Any]:
    """Move this incident's reports onto ``target_incident_id``."""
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
    return await _commit(
        session,
        duplicate_review.split_observation(
            session, principal, observation_id=observation_id, reason=command.reason
        ),
    )
