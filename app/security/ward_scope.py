"""Staff limited to some wards of their municipality.

A municipality-wide account (``ward_limited`` false) sees its whole municipality. A
ward-limited one sees an incident only when it lies in one of its wards: by the ward
saved on the incident, or else by the incident's point inside the ward's boundary. An
incident in no ward (for example where a ward outline is missing) is left to
municipality-wide staff.
A ward-limited account with no wards left matches nothing here, and the guards refuse
it before it gets this far (``Principal.wards_missing``).
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import HTTPException
from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.domain.core_models import Ward
from app.domain.models import Incident
from app.security.rbac import Principal

OUTSIDE = "This is outside the wards your account covers"


def in_wards(ward_ids: frozenset[uuid.UUID]) -> ColumnElement[bool]:
    """SQL: the incident lies in one of these wards."""
    ids = sorted(ward_ids)
    return or_(
        Incident.ward_id.in_(ids),
        and_(
            Incident.ward_id.is_(None),
            exists().where(
                Ward.id.in_(ids),
                Ward.municipality_id == Incident.municipality_id,
                func.ST_Covers(Ward.geometry, Incident.location),
            ),
        ),
    )


def scoped(query: Any, principal: Principal) -> Any:
    """Add the ward limit to a query over incidents, if the account has one."""
    if principal.ward_limited:
        query = query.where(in_wards(principal.ward_ids))
    return query


async def incident_in_scope(db: AsyncSession, principal: Principal, incident: Incident) -> bool:
    if not principal.ward_limited:
        return True
    found = await db.scalar(
        select(Incident.id).where(Incident.id == incident.id, in_wards(principal.ward_ids))
    )
    return found is not None


async def require_incident(db: AsyncSession, principal: Principal, incident: Incident) -> None:
    if not await incident_in_scope(db, principal, incident):
        raise HTTPException(status_code=403, detail=OUTSIDE)


async def require_incident_ids(
    db: AsyncSession, principal: Principal, ids: list[uuid.UUID]
) -> None:
    """Every incident named must lie in the account's wards (unknown ids are left to
    the caller, which answers 404 for them)."""
    if not principal.ward_limited or not ids:
        return
    # Count rather than negate: in_wards() can be NULL (no saved ward), and NOT NULL
    # is NULL in SQL, so "not in the wards" would quietly match nothing.
    found = set((await db.scalars(select(Incident.id).where(Incident.id.in_(ids)))).all())
    inside = set(
        (
            await db.scalars(
                select(Incident.id).where(Incident.id.in_(ids), in_wards(principal.ward_ids))
            )
        ).all()
    )
    if found - inside:
        raise HTTPException(status_code=403, detail=OUTSIDE)


def point_in_wards(
    ward_ids: frozenset[uuid.UUID], location: Any, municipality_id: Any = None
) -> ColumnElement[bool]:
    """SQL: a point (an observation's location) lies in one of these wards. With its
    municipality, a point in a gap between ward outlines counts for the municipality's
    nearest ward within 300 m (``civix_ward_at``, as incidents are placed)."""
    ids = sorted(ward_ids)
    inside = exists().where(Ward.id.in_(ids), func.ST_Covers(Ward.geometry, location))
    if municipality_id is None:
        return inside
    chosen = func.civix_ward_at(municipality_id, location).table_valued("ward_id", "how")
    return or_(inside, exists().select_from(chosen).where(chosen.c.ward_id.in_(ids)))


def require_ward(principal: Principal, ward: Ward) -> None:
    """A ward the request names must be one of the account's wards."""
    if principal.ward_limited and ward.id not in principal.ward_ids:
        raise HTTPException(status_code=403, detail=OUTSIDE)


async def require_area(db: AsyncSession, principal: Principal, geometry: Any) -> None:
    """An area (a drawn polygon, a circle) must have its centre in one of the account's
    wards. The centre, not the whole area, so a circle around an incident near a ward's
    edge still counts."""
    if not principal.ward_limited:
        return
    inside = await db.scalar(
        select(func.count())
        .select_from(Ward)
        .where(
            Ward.id.in_(sorted(principal.ward_ids)),
            func.ST_Covers(Ward.geometry, func.ST_PointOnSurface(geometry)),
        )
    )
    if not inside:
        raise HTTPException(status_code=403, detail=OUTSIDE)


async def ward_codes(db: AsyncSession, ward_ids: frozenset[uuid.UUID]) -> list[str]:
    if not ward_ids:
        return []
    codes = (await db.scalars(select(Ward.code).where(Ward.id.in_(sorted(ward_ids))))).all()
    return sorted(codes, key=lambda code: (len(code), code))
