"""Suggest the responsible office for an incident; an official can change it."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.incident_access import load_incident
from app.application.offices import DRAFT_NOTICE, Office
from app.domain.enums import IncidentStatus
from app.infrastructure.database import get_db
from app.security.auth import require_permission
from app.security.rbac import Permission, Principal
from app.services import lifecycle
from app.services.office_assignment import ResolvedOffice, resolve_office

router = APIRouter(tags=["responsible-office"])


class OfficeChoice(BaseModel):
    office: str = Field(min_length=2, max_length=64)
    reason: str = Field(min_length=4, max_length=2000)


def _office(office: Office) -> dict[str, str]:
    return {"key": office.key, "name_en": office.name_en, "name_ne": office.name_ne}


def describe(resolved: ResolvedOffice) -> dict[str, Any]:
    return {
        "office": _office(resolved.office),
        "status": resolved.status,
        "draft": resolved.draft,
        "basis": resolved.basis,
        "notice": DRAFT_NOTICE if resolved.draft else None,
        "available_offices": [_office(o) for o in resolved.table.offices.values()],
    }


@router.get("/incidents/{incident_id}/responsible-office")
async def get_responsible_office(
    incident_id: str,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_permission(Permission.VIEW_INTERNAL_OBSERVATIONS)),
) -> dict[str, Any]:
    incident = await load_incident(session, incident_id, principal)
    return describe(await resolve_office(session, incident))


@router.post("/incidents/{incident_id}/responsible-office")
async def choose_responsible_office(
    incident_id: str,
    payload: OfficeChoice,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_permission(Permission.ASSIGN_INCIDENT)),
) -> dict[str, Any]:
    """Confirm the suggestion or pick another office. Recorded and audited."""
    incident = await load_incident(session, incident_id, principal)
    if incident.status is IncidentStatus.DISMISSED:
        raise HTTPException(status_code=409, detail="A dismissed incident has no office")
    before = await resolve_office(session, incident)
    chosen = before.table.get(payload.office)
    if chosen is None:
        raise HTTPException(status_code=422, detail=f"Unknown office: {payload.office}")

    incident.assigned_authority = chosen.key
    lifecycle.record(
        session,
        incident,
        event_type="responsible_office_set",
        previous_state=before.office.key,
        new_state=chosen.key,
        actor_user_id=principal.user_id,
        explanation=payload.reason,
        metadata={"was_draft": before.draft},
    )
    lifecycle.audit(
        session,
        incident,
        actor_user_id=principal.user_id,
        action="incident.office.set",
        previous={"office": before.office.key, "status": before.status},
        new={"office": chosen.key, "status": "CHOSEN_BY_OFFICIAL"},
        reason=payload.reason,
    )
    await session.commit()
    return describe(await resolve_office(session, incident))
