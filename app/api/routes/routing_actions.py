"""Approval-gated authoritative road closure and rerouting actions."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.core_schemas import ApprovalCommand, RoutingActionCreate
from app.application.publication import (
    PublicationContext,
    assert_routing_action_publishable,
)
from app.domain.core_models import AuditLog, RoutingAction
from app.domain.enums import ApprovalState, PublicVerificationState, ReviewRequirement
from app.domain.models import Incident
from app.infrastructure.database import get_db
from app.security.auth import require_permission
from app.security.rbac import Permission, Principal

router = APIRouter(tags=["routing-actions"])


@router.post("/routes", status_code=201)
async def propose_routing_action(
    payload: RoutingActionCreate,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_permission(Permission.APPROVE_REROUTE)),
) -> dict[str, str]:
    if principal.municipality_id is None:
        raise HTTPException(status_code=422, detail="A municipality context is required")
    result = await session.execute(
        select(Incident).where(Incident.id.in_(payload.trigger_incident_ids))
    )
    incidents = list(result.scalars().all())
    if len(incidents) != len(set(payload.trigger_incident_ids)):
        raise HTTPException(status_code=422, detail="Unknown trigger incident")
    if any(item.municipality_id != principal.municipality_id for item in incidents):
        raise HTTPException(status_code=403, detail="Cross-municipality routing action")

    action = RoutingAction(
        trigger_incident_ids=payload.trigger_incident_ids,
        affected_road_segment_ids=payload.affected_road_segment_ids,
        proposed_restrictions=payload.proposed_restrictions,
        generated_alternatives=payload.generated_alternatives,
        approval_state=ApprovalState.PENDING,
        valid_from=payload.valid_from,
        valid_until=payload.valid_until,
    )
    session.add(action)
    await session.commit()
    return {"routing_action_id": str(action.id), "approval_state": action.approval_state.value}


@router.post("/routes/{action_id}/approval")
async def approve_or_publish_routing_action(
    action_id: str,
    payload: ApprovalCommand,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_permission(Permission.APPROVE_ROAD_CLOSURE)),
) -> dict[str, str]:
    result = await session.execute(select(RoutingAction).where(RoutingAction.id == action_id))
    action = result.scalars().first()
    if action is None:
        raise HTTPException(status_code=404, detail="Routing action not found")
    incidents_result = await session.execute(
        select(Incident).where(Incident.id.in_(action.trigger_incident_ids))
    )
    incidents = list(incidents_result.scalars().all())
    if not incidents or any(
        item.municipality_id != principal.municipality_id for item in incidents
    ):
        raise HTTPException(status_code=403, detail="Cross-municipality routing action")

    if payload.approval_state is ApprovalState.PUBLISHED:
        if action.approval_state is not ApprovalState.APPROVED:
            raise HTTPException(
                status_code=409, detail="Routing action must be approved before publishing"
            )
        human_verified = all(
            item.public_verification_status is PublicVerificationState.HUMAN_VERIFIED
            for item in incidents
        )
        try:
            assert_routing_action_publishable(
                PublicationContext(
                    review_requirement=ReviewRequirement.SUPERVISOR_APPROVAL,
                    human_verified=human_verified,
                    approval_state=ApprovalState.APPROVED,
                )
            )
        except PermissionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        action.published_at = datetime.now(UTC)

    action.approval_state = payload.approval_state
    action.approved_by_user_id = principal.user_id
    session.add(
        AuditLog(
            actor_user_id=principal.user_id,
            municipality_id=principal.municipality_id,
            action="routing_action.approval",
            resource_type="routing_action",
            resource_id=action_id,
            new_value={"state": payload.approval_state.value},
            reason=payload.explanation,
        )
    )
    await session.commit()
    return {"routing_action_id": action_id, "approval_state": action.approval_state.value}
