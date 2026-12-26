"""Public ward scoreboard: open issues and how long fixes take, per ward.

Built only from incidents that are already public, so a suppressed or private
report never changes a ward's numbers. An incident belongs to the ward saved on
it, or else to the ward whose boundary contains it.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.public import PUBLIC_STATES
from app.domain.core_models import Municipality, Ward
from app.domain.enums import IncidentStatus
from app.domain.models import Incident
from app.infrastructure.database import get_db

router = APIRouter(tags=["public"])

METHOD = (
    "Open issues: public incidents not yet fixed or closed. Median days to fix: the middle "
    "time from first report to being marked fixed, over incidents currently marked fixed."
)


@router.get("/public/wards/scoreboard")
async def ward_scoreboard(
    municipality: str | None = Query(default=None, description="Municipality code"),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    in_ward = or_(
        Incident.ward_id == Ward.id,
        and_(Incident.ward_id.is_(None), func.ST_Covers(Ward.geometry, Incident.location)),
    )
    fixed = Incident.status == IncidentStatus.RESOLVED
    days_to_fix = (
        func.extract(
            "epoch",
            Incident.resolved_at - func.coalesce(Incident.first_seen_at, Incident.created_at),
        )
        / 86400
    )
    query = (
        select(
            Ward.id,
            Ward.code,
            Ward.name,
            Municipality.code,
            Municipality.name,
            func.count(Incident.id).filter(
                Incident.status.not_in([IncidentStatus.RESOLVED, IncidentStatus.DISMISSED])
            ),
            func.count(Incident.id).filter(fixed),
            func.percentile_cont(0.5)
            .within_group(func.greatest(days_to_fix, 0))
            .filter(and_(fixed, Incident.resolved_at.is_not(None))),
        )
        .select_from(Ward)
        .join(Municipality, Municipality.id == Ward.municipality_id)
        .outerjoin(
            Incident,
            and_(
                in_ward,
                Incident.public_visibility_status.in_(PUBLIC_STATES),
                Incident.status != IncidentStatus.DISMISSED,
            ),
        )
        .group_by(Ward.id, Ward.code, Ward.name, Municipality.code, Municipality.name)
    )
    if municipality:
        query = query.where(Municipality.code == municipality)

    rows = (await session.execute(query)).all()
    wards = [
        {
            "ward_id": str(ward_id),
            "ward_code": code,
            "ward_name": name,
            "municipality_code": m_code,
            "municipality_name": m_name,
            "open_issues": open_n,
            "fixed_issues": fixed_n,
            "median_days_to_fix": round(float(median), 1) if median is not None else None,
        }
        for ward_id, code, name, m_code, m_name, open_n, fixed_n, median in rows
    ]
    wards.sort(key=lambda w: (-w["open_issues"], w["municipality_code"], w["ward_code"]))
    return {"method": METHOD, "wards": wards}
