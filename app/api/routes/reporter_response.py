"""The citizen who reported a problem confirms it is fixed, or says it is not.

Only someone whose own report is part of the incident may answer, and only for
seven days after the incident was resolved. Who the caller is comes from
``get_principal``, so this route does not depend on how login is done.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.core_models import IncidentObservation
from app.domain.enums import IncidentStatus, PublicVerificationState
from app.domain.models import Incident, Observation
from app.infrastructure.database import get_db
from app.security.auth import get_principal
from app.security.rbac import Principal
from app.services import lifecycle
from app.services.workflows import enqueue_domain_event

router = APIRouter(tags=["reporter-response"])


class ReporterAnswer(StrEnum):
    CONFIRMED = "CONFIRMED"
    NOT_FIXED = "NOT_FIXED"


class ReporterResponse(BaseModel):
    answer: ReporterAnswer
    note: str | None = Field(default=None, min_length=4, max_length=2000)


async def _incident_for_reporter(
    session: AsyncSession, incident_id: UUID, principal: Principal
) -> Incident:
    """The incident, if this user reported it. Anyone else gets the same 404."""
    result = await session.execute(
        select(Incident)
        .join(IncidentObservation, IncidentObservation.incident_id == Incident.id)
        .join(Observation, Observation.id == IncidentObservation.observation_id)
        .where(Incident.id == incident_id, Observation.submitting_user_id == principal.user_id)
        .limit(1)
    )
    incident = result.scalars().first()
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    return incident


@router.post("/incidents/{incident_id}/reporter-response")
async def respond_to_resolution(
    incident_id: UUID,
    payload: ReporterResponse,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    incident = await _incident_for_reporter(session, incident_id, principal)
    if incident.status is not IncidentStatus.RESOLVED or incident.resolved_at is None:
        raise HTTPException(status_code=409, detail="This incident is not waiting for a response")
    deadline = incident.resolved_at + lifecycle.CONFIRMATION_WINDOW
    if datetime.now(UTC) > deadline:
        raise HTTPException(status_code=409, detail="The 7 days to respond have passed")
    if incident.public_verification_status is PublicVerificationState.RESOLUTION_VERIFIED:
        raise HTTPException(status_code=409, detail="The fix has already been confirmed")

    if payload.answer is ReporterAnswer.CONFIRMED:
        incident.public_verification_status = PublicVerificationState.RESOLUTION_VERIFIED
        incident.operational_status = "RESOLVED_CONFIRMED_BY_REPORTER"
        lifecycle.record(
            session,
            incident,
            event_type="resolution_confirmed",
            previous_state=incident.status.value,
            new_state=incident.status.value,
            actor_user_id=principal.user_id,
            explanation=payload.note,
        )
        lifecycle.audit(
            session,
            incident,
            actor_user_id=principal.user_id,
            action="incident.resolution.confirm",
            previous={"public_verification": PublicVerificationState.RESOLUTION_PENDING.value},
            new={"public_verification": PublicVerificationState.RESOLUTION_VERIFIED.value},
            reason=payload.note,
        )
        await enqueue_domain_event(
            session,
            aggregate_type="incident",
            aggregate_id=incident.id,
            event_type="incident.resolution_confirmed",
            payload={},
        )
    else:
        await lifecycle.reopen(
            session,
            incident,
            actor_user_id=principal.user_id,
            reason=payload.note or "The reporter says the problem is not fixed",
            operational_status="REOPENED_BY_REPORTER",
            by_reporter=True,
        )
    await session.commit()
    return {
        "incident_id": str(incident.id),
        "status": incident.status.value,
        "public_verification": incident.public_verification_status.value,
    }
