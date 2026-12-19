"""Which ward an incident is in."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.core_models import Ward
from app.domain.models import Incident


async def ward_of(session: AsyncSession, incident: Incident) -> Ward | None:
    """The ward saved on the incident, or else the ward whose boundary contains it."""
    if incident.ward_id is not None:
        return await session.get(Ward, incident.ward_id)
    if incident.location is None or incident.municipality_id is None:
        return None
    result = await session.execute(
        select(Ward)
        .where(
            Ward.municipality_id == incident.municipality_id,
            func.ST_Covers(Ward.geometry, incident.location),
        )
        .order_by(Ward.code)
        .limit(1)
    )
    return result.scalars().first()
