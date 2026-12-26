"""Load an incident for an official, with the municipality and ward checks every route needs."""

from __future__ import annotations

import uuid

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.models import Incident
from app.security.rbac import Principal, assert_same_municipality
from app.security.ward_scope import require_incident


async def load_incident(session: AsyncSession, incident_id: str, principal: Principal) -> Incident:
    try:  # a malformed id is simply "not found", not a server error
        wanted = uuid.UUID(str(incident_id))
    except ValueError:
        raise HTTPException(status_code=404, detail="Incident not found") from None
    result = await session.execute(select(Incident).where(Incident.id == wanted))
    incident = result.scalars().first()
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    if incident.municipality_id is None:
        raise HTTPException(status_code=409, detail="Incident is not assigned to a municipality")
    try:
        assert_same_municipality(principal, incident.municipality_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    await require_incident(session, principal, incident)
    return incident
