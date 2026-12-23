"""The ward each incident is in: the ward saved on it, or the one its point lies in."""

from __future__ import annotations

import uuid
from collections.abc import Iterable

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.core_models import Ward
from app.domain.models import Incident


async def wards_of(db: AsyncSession, incident_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, Ward]:
    """Incident id -> ward, for the incidents that are in a loaded ward."""
    ids = sorted(set(incident_ids))
    if not ids:
        return {}
    rows = await db.execute(
        select(Incident.id, Ward)
        .join(
            Ward,
            or_(
                Incident.ward_id == Ward.id,
                and_(
                    Incident.ward_id.is_(None),
                    Ward.municipality_id == Incident.municipality_id,
                    func.ST_Covers(Ward.geometry, Incident.location),
                ),
            ),
        )
        .where(Incident.id.in_(ids))
        .order_by(Incident.id, Ward.code)
    )
    found: dict[uuid.UUID, Ward] = {}
    for incident_id, ward in rows.tuples().all():
        found.setdefault(incident_id, ward)
    return found
