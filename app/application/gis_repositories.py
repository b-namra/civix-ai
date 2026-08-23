"""Application-layer repositories for persisted GIS entities."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.geometry import geometry_to_point
from app.application.schemas import CriticalFacilitySchema
from app.domain.gis_models import CriticalFacility


async def list_critical_facilities(
    session: AsyncSession,
    *,
    facility_type: str | None = None,
    limit: int = 200,
    offset: int = 0,
) -> list[CriticalFacilitySchema]:
    """Return persisted critical facilities, optionally filtered by type."""
    stmt = select(CriticalFacility).order_by(CriticalFacility.name.asc())
    if facility_type is not None:
        stmt = stmt.where(CriticalFacility.facility_type == facility_type)
    result = await session.execute(stmt.limit(limit).offset(offset))
    return [
        CriticalFacilitySchema(
            id=str(facility.id),
            osm_id=facility.osm_id,
            name=facility.name,
            facility_type=facility.facility_type,
            location=geometry_to_point(facility.geometry),
            metadata=facility.osm_metadata,
            created_at=facility.created_at,
            updated_at=facility.updated_at,
        )
        for facility in result.scalars().all()
    ]


__all__ = ["list_critical_facilities"]
