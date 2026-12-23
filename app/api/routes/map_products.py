"""Municipal map products with drill-down provenance."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.core_models import HeatmapCell, RoadState
from app.domain.enums import HeatmapType
from app.domain.models import Incident
from app.infrastructure.database import get_db
from app.security import ward_scope
from app.security.auth import require_permission
from app.security.rbac import Permission, Principal

router = APIRouter(tags=["map"])


@router.get("/map/incidents")
async def map_incidents(
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_permission(Permission.VIEW_INTERNAL_OBSERVATIONS)),
) -> list[dict[str, Any]]:
    if principal.municipality_id is None:
        return []
    result = await session.execute(
        ward_scope.scoped(
            select(Incident).where(Incident.municipality_id == principal.municipality_id),
            principal,
        )
    )
    return [
        {
            "id": str(item.id),
            "category": item.canonical_category.value,
            "severity": item.severity_score,
            "impact": item.impact_score,
            "priority": item.priority_score,
            "confidence": item.confidence,
            "public_state": item.public_visibility_status.value,
            "observation_count": item.observation_count,
        }
        for item in result.scalars().all()
    ]


@router.get("/map/heatmaps")
async def map_heatmaps(
    heatmap_type: HeatmapType = Query(default=HeatmapType.OVERALL_CIVIC_PRESSURE),
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_permission(Permission.VIEW_INTERNAL_OBSERVATIONS)),
) -> list[dict[str, Any]]:
    if principal.municipality_id is None:
        return []
    result = await session.execute(
        select(HeatmapCell).where(
            HeatmapCell.municipality_id == principal.municipality_id,
            HeatmapCell.heatmap_type == heatmap_type,
        )
    )
    return [
        {
            "cell_id": str(cell.id),
            "type": cell.heatmap_type.value,
            "score": cell.score,
            "components": cell.components,
            "contributing_incident_ids": cell.contributing_incident_ids,
            "score_version": cell.score_version,
            "computed_at": cell.computed_at,
        }
        for cell in result.scalars().all()
    ]


@router.get("/map/roads")
async def map_roads(
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_permission(Permission.VIEW_INTERNAL_OBSERVATIONS)),
) -> list[dict[str, Any]]:
    result = await session.execute(
        select(RoadState).order_by(RoadState.created_at.desc()).limit(1000)
    )
    return [
        {
            "id": str(state.id),
            "road_segment_id": str(state.road_segment_id),
            "state": state.state.value,
            "provenance": state.provenance,
            "valid_from": state.valid_from,
            "valid_until": state.valid_until,
        }
        for state in result.scalars().all()
    ]
