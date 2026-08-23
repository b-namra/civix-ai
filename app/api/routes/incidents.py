"""Incident read routes.

Note: route handlers contain only orchestration — they delegate all data access
to the application-layer repositories and contain no business logic.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.repositories import get_incident, list_incidents
from app.infrastructure.database import get_db

router = APIRouter(tags=["incidents"])


@router.get("/incidents")
async def get_incidents(
    session: AsyncSession = Depends(get_db),
    status: str | None = Query(default=None, description="Filter by incident status"),
    category: str | None = Query(default=None, description="Filter by canonical category"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> list[dict[str, Any]]:
    """Return a page of incidents."""
    incidents = await list_incidents(
        session, status=status, category=category, limit=limit, offset=offset
    )
    return [incident.model_dump(mode="json") for incident in incidents]


@router.get("/incidents/{incident_id}")
async def get_incident_by_id(
    incident_id: str,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return a single incident by id, or 404 if not found."""
    incident = await get_incident(session, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    return incident.model_dump(mode="json")
