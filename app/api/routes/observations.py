"""Observation read routes.

Route handlers contain only orchestration and delegate to application-layer
repositories. No business or persistence logic lives here.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.repositories import get_observation
from app.infrastructure.database import get_db

router = APIRouter(tags=["observations"])


@router.get("/observations/{observation_id}")
async def get_observation_by_id(
    observation_id: str,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return a single observation by id, or 404 if not found."""
    observation = await get_observation(session, observation_id)
    if observation is None:
        raise HTTPException(status_code=404, detail="Observation not found")
    return observation.model_dump(mode="json")
