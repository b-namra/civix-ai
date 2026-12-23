"""Observation read routes.

Route handlers contain only orchestration and delegate to application-layer
repositories. No business or persistence logic lives here.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.repositories import get_observation, list_observations
from app.application.schemas import ObservationSchema
from app.infrastructure.database import get_db
from app.security.auth import require_permission
from app.security.rbac import Permission, Principal

router = APIRouter(tags=["observations"])


@router.get("/observations", response_model=list[ObservationSchema])
async def get_observations(
    session: AsyncSession = Depends(get_db),
    source_type: str | None = Query(default=None, description="Filter by source type"),
    category: str | None = Query(default=None, description="Filter by event category"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    principal: Principal = Depends(require_permission(Permission.VIEW_INTERNAL_OBSERVATIONS)),
) -> list[ObservationSchema]:
    """Return a page of recent persisted observations."""
    items = await list_observations(
        session,
        source_type=source_type,
        category=category,
        limit=limit,
        offset=offset,
        municipality_id=str(principal.municipality_id) if principal.municipality_id else None,
        ward_ids=principal.ward_ids,
    )
    return items


@router.get("/observations/{observation_id}")
async def get_observation_by_id(
    observation_id: str,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_permission(Permission.VIEW_INTERNAL_OBSERVATIONS)),
) -> dict[str, Any]:
    """Return a single observation by id, or 404 if not found."""
    observation = await get_observation(
        session,
        observation_id,
        municipality_id=str(principal.municipality_id) if principal.municipality_id else None,
        ward_ids=principal.ward_ids,
    )
    if observation is None:
        raise HTTPException(status_code=404, detail="Observation not found")
    return observation.model_dump(mode="json")
