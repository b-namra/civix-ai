"""Ready-to-send complaint text for offices that do not use Civix."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.incident_access import load_incident
from app.application import complaint_text
from app.application.geometry import geometry_to_point
from app.application.offices import DRAFT_NOTICE
from app.domain.core_models import Municipality
from app.domain.enums import IncidentStatus
from app.infrastructure.database import get_db
from app.security.auth import require_permission
from app.security.rbac import Permission, Principal
from app.services.office_assignment import resolve_office
from app.services.wards import ward_of

router = APIRouter(tags=["complaints"])


@router.get("/incidents/{incident_id}/complaint")
async def complaint(
    incident_id: str,
    office: str | None = Query(default=None, description="Office key; default is the incident's"),
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_permission(Permission.VIEW_INTERNAL_OBSERVATIONS)),
) -> dict[str, Any]:
    """Complaint letters in English and Nepali. Nothing is sent from here."""
    incident = await load_incident(session, incident_id, principal)
    point = geometry_to_point(incident.location)
    if point is None or incident.status is IncidentStatus.DISMISSED:
        raise HTTPException(status_code=409, detail="This incident has no complaint to send")

    resolved = await resolve_office(session, incident)
    target = resolved.table.get(office) if office else resolved.office
    if target is None:
        raise HTTPException(status_code=422, detail=f"Unknown office: {office}")

    ward = await ward_of(session, incident)
    municipality = (
        await session.get(Municipality, incident.municipality_id)
        if incident.municipality_id
        else None
    )
    facts = complaint_text.ComplaintFacts(
        reference=str(incident.id),
        category=incident.canonical_category,
        status=incident.status,
        latitude=point.latitude,
        longitude=point.longitude,
        first_reported=incident.first_seen_at,
        report_count=max(incident.observation_count, 1),
        office=target,
        ward_code=ward.code if ward else None,
        ward_name=ward.name if ward else None,
        municipality_name=municipality.name if municipality else None,
    )
    # A suggestion stays a draft until an official chooses; naming ?office= is a choice.
    is_draft = resolved.draft and office is None
    return {
        "office": {"key": target.key, "name_en": target.name_en, "name_ne": target.name_ne},
        "office_is_draft": is_draft,
        "notice": DRAFT_NOTICE if is_draft else None,
        "english": complaint_text.english(facts),
        "nepali": complaint_text.nepali(facts),
    }
