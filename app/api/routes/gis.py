"""GIS context API routes (Phase 1)."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.criticality import extract_context_features
from app.application.gis_repositories import list_critical_facilities
from app.application.schemas import CriticalFacilitySchema
from app.domain.gis_models import GISContextSnapshot
from app.infrastructure.database import get_db
from app.services.context_enrichment import enrich_incident_context

logger = logging.getLogger(__name__)

router = APIRouter(tags=["gis"])


@router.get("/gis/facilities", response_model=list[CriticalFacilitySchema])
async def get_critical_facilities(
    session: AsyncSession = Depends(get_db),
    facility_type: str | None = Query(default=None, description="Filter by facility type"),
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> list[CriticalFacilitySchema]:
    """Return a page of persisted critical facilities."""
    facilities = await list_critical_facilities(
        session,
        facility_type=facility_type,
        limit=limit,
        offset=offset,
    )
    return facilities


@router.get("/gis/context")
async def get_gis_context(
    lat: float,
    lon: float,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return GIS context features for a geographic point."""
    features = await extract_context_features(session, lat, lon)
    return {
        "ward_id": features.ward_id,
        "road_class": features.road_class,
        "hospital_distance_m": features.hospital_distance_m,
        "school_distance_m": features.school_distance_m,
        "critical_facility_count_500m": features.critical_facility_count_500m,
        "historical_incident_count_100m_12m": features.historical_incident_count_100m_12m,
        "facility_count_500m": features.facility_count_500m,
    }


@router.post("/incidents/{incident_id}/enrich")
async def enrich_incident(
    incident_id: str,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Trigger GIS context enrichment for an incident."""
    result = await enrich_incident_context(incident_id, session)
    if result is None:
        raise HTTPException(
            status_code=404,
            detail="Incident not found or has no location",
        )
    return result


@router.get("/incidents/{incident_id}/context")
async def get_incident_context(
    incident_id: str,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return stored GIS context for an incident."""
    stmt = select(GISContextSnapshot).where(GISContextSnapshot.incident_id == incident_id)
    result = await session.execute(stmt)
    snapshot = result.scalars().first()
    if snapshot is None:
        raise HTTPException(status_code=404, detail="No GIS context for this incident")
    return {
        "ward_id": snapshot.ward_id,
        "road_class": snapshot.road_class,
        "hospital_distance_m": snapshot.hospital_distance_m,
        "school_distance_m": snapshot.school_distance_m,
        "critical_facility_count_500m": snapshot.critical_facility_count_500m,
        "historical_incident_count_100m_12m": snapshot.historical_incident_count_100m_12m,
        "facility_count_500m": snapshot.facility_count_500m,
        "computed_at": snapshot.computed_at.isoformat() if snapshot.computed_at else None,
        "dataset_version": snapshot.dataset_version,
    }


__all__ = ["router"]
