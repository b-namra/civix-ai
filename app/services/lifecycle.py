"""One place that moves an incident through its state machine.

``IncidentStatus`` already says which moves are legal. Every route that changes
a status goes through :func:`move`, so a route cannot skip a step (for example
jump a DISMISSED incident back to VERIFIED). Callers commit.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.core_models import AuditLog
from app.domain.enums import IncidentStatus, PublicVerificationState, PublicVisibilityState
from app.domain.models import Incident, IncidentEvent
from app.services.workflows import enqueue_domain_event

#: How long a reporter may confirm a fix or reopen it after it was resolved.
CONFIRMATION_WINDOW = timedelta(days=7)


class IllegalTransition(Exception):
    """The requested move is not in the state machine. Routes answer 409."""


def move(incident: Incident, target: IncidentStatus) -> IncidentStatus:
    """Set ``incident.status`` to ``target`` if the state machine allows it.

    Returns the previous status.
    """
    previous = incident.status
    if not previous.can_transition_to(target):
        raise IllegalTransition(
            f"An incident that is {previous.value} cannot become {target.value}"
        )
    incident.status = target
    return previous


def record(
    session: AsyncSession,
    incident: Incident,
    *,
    event_type: str,
    previous_state: str | None,
    new_state: str | None,
    actor_user_id: uuid.UUID | None,
    explanation: str | None,
    metadata: dict[str, Any] | None = None,
) -> None:
    session.add(
        IncidentEvent(
            incident_id=incident.id,
            event_type=event_type,
            previous_state=previous_state,
            new_state=new_state,
            actor_user_id=actor_user_id,
            actor=str(actor_user_id) if actor_user_id else None,
            explanation=explanation,
            event_metadata=metadata,
        )
    )


def audit(
    session: AsyncSession,
    incident: Incident,
    *,
    actor_user_id: uuid.UUID | None,
    action: str,
    previous: dict[str, Any] | None,
    new: dict[str, Any] | None,
    reason: str | None,
) -> None:
    session.add(
        AuditLog(
            actor_user_id=actor_user_id,
            municipality_id=incident.municipality_id,
            action=action,
            resource_type="incident",
            resource_id=str(incident.id),
            previous_value=previous,
            new_value=new,
            reason=reason,
        )
    )


async def reopen(
    session: AsyncSession,
    incident: Incident,
    *,
    actor_user_id: uuid.UUID,
    reason: str,
    operational_status: str,
    by_reporter: bool = False,
) -> None:
    """RESOLVED -> REOPENED, and take the incident back out of "fixed" on the public side."""
    previous = move(incident, IncidentStatus.REOPENED)
    incident.operational_status = operational_status
    incident.resolved_at = None
    incident.public_verification_status = PublicVerificationState.HUMAN_VERIFIED
    if incident.public_visibility_status is PublicVisibilityState.RESOLVED_PUBLIC:
        incident.public_visibility_status = PublicVisibilityState.VERIFIED_PUBLIC
    record(
        session,
        incident,
        event_type="incident_reopened",
        previous_state=previous.value,
        new_state=IncidentStatus.REOPENED.value,
        actor_user_id=actor_user_id,
        explanation=reason,
        metadata={"by_reporter": by_reporter},
    )
    audit(
        session,
        incident,
        actor_user_id=actor_user_id,
        action="incident.reopen.reporter" if by_reporter else "incident.reopen",
        previous={"status": previous.value},
        new={"status": IncidentStatus.REOPENED.value},
        reason=reason,
    )
    await enqueue_domain_event(
        session,
        aggregate_type="incident",
        aggregate_id=incident.id,
        event_type="incident.reopened",
        payload={"reason": reason, "by_reporter": by_reporter},
    )
