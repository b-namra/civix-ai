"""The signed-in person's own reports, each with the road it is about and its status now."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.models import Observation
from app.infrastructure.database import get_db
from app.roadevidence.linking import current_status
from app.routing.service import get_routing_service
from app.security.auth import get_principal
from app.security.rbac import Principal

router = APIRouter(tags=["reports"])


@router.get("/me/reports")
async def my_reports(
    limit: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(get_principal),
) -> list[dict[str, Any]]:
    """Newest first: civic reports (observations) and road reports.

    ``road_status`` is the road's status now: ok, caution, likely_blocked or closed,
    or null when the report is not linked to a road.
    """
    service = get_routing_service()
    me = str(principal.user_id)
    observations = (
        (
            await session.execute(
                select(Observation)
                .where(Observation.submitting_user_id == principal.user_id)
                .order_by(Observation.received_at.desc())
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    items = await service.evidence_board.repository.items_by_reporter(me, limit * 2)
    fed = {item.observation_id: item for item in items if item.observation_id}
    statuses: dict[str, str | None] = {}

    async def status(stretch: str | None) -> str | None:
        if stretch is None:
            return None
        if stretch not in statuses:
            statuses[stretch] = await current_status(service, stretch)
        return statuses[stretch]

    reports: list[dict[str, Any]] = []
    for obs in observations:
        road = fed.get(str(obs.id))
        reports.append(
            {
                "kind": "observation",
                "id": str(obs.id),
                "submitted_at": obs.received_at,
                "observed_at": obs.observed_at,
                "category": obs.submitter_category,
                "description": obs.description,
                "incident_id": str(obs.incident_id) if obs.incident_id else None,
                "road_stretch_id": obs.road_stretch_id,
                "road_status": await status(obs.road_stretch_id),
                "road_condition": road.condition.value if road else None,
            }
        )
    for item in items:
        if item.observation_id:
            continue
        reports.append(
            {
                "kind": "road_report",
                "id": item.id,
                "submitted_at": item.created_at,
                "observed_at": item.observed_at,
                "road_stretch_id": item.stretch_id,
                "road_status": await status(item.stretch_id),
                "road_condition": item.condition.value,
                "notes": item.notes,
            }
        )
    reports.sort(key=lambda r: r["submitted_at"] or r["observed_at"], reverse=True)
    return reports[:limit]
