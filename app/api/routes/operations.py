"""Municipal command API with RBAC, review, visibility, and audit invariants."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.core_schemas import (
    AlertCreate,
    ApprovalCommand,
    IncidentReviewCreate,
    VisibilityDecisionCreate,
)
from app.application.publication import (
    PublicationContext,
    assert_alert_publishable,
    validate_visibility_decision,
)
from app.application.review_policy import ConsequenceAwareReviewPolicy, ReviewContext
from app.domain.core_models import (
    Alert,
    AuditLog,
    IncidentReview,
    PublicVisibilityDecision,
)
from app.domain.enums import (
    ApprovalState,
    IncidentStatus,
    PublicVerificationState,
    PublicVisibilityState,
    ReviewDecision,
)
from app.domain.models import Incident, IncidentEvent
from app.infrastructure.database import get_db
from app.security.auth import require_permission
from app.security.rbac import Permission, Principal, assert_same_municipality
from app.services.workflows import enqueue_domain_event

router = APIRouter(tags=["municipal-operations"])


async def _incident(session: AsyncSession, incident_id: str, principal: Principal) -> Incident:
    result = await session.execute(select(Incident).where(Incident.id == incident_id))
    incident = result.scalars().first()
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    if incident.municipality_id is None:
        raise HTTPException(status_code=409, detail="Incident is not assigned to a municipality")
    try:
        assert_same_municipality(principal, incident.municipality_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return incident


def _audit(
    session: AsyncSession,
    principal: Principal,
    *,
    action: str,
    resource_type: str,
    resource_id: str,
    previous: dict[str, Any] | None,
    new: dict[str, Any] | None,
    reason: str | None,
) -> None:
    session.add(
        AuditLog(
            actor_user_id=principal.user_id,
            municipality_id=principal.municipality_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            previous_value=previous,
            new_value=new,
            reason=reason,
        )
    )


@router.post("/incidents/{incident_id}/review", status_code=201)
async def review_incident(
    incident_id: str,
    payload: IncidentReviewCreate,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_permission(Permission.VERIFY_INCIDENT)),
) -> dict[str, Any]:
    incident = await _incident(session, incident_id, principal)
    previous = {
        "category": incident.canonical_category.value,
        "severity": incident.severity_score,
        "status": incident.status.value,
    }
    if payload.category_correction is not None:
        if not principal.can(Permission.ALTER_CLASSIFICATION):
            raise HTTPException(status_code=403, detail="Missing classification permission")
        incident.canonical_category = payload.category_correction
    if payload.severity_correction is not None:
        if not principal.can(Permission.CHANGE_SEVERITY):
            raise HTTPException(status_code=403, detail="Missing severity permission")
        incident.severity_score = payload.severity_correction
    if payload.decision in {ReviewDecision.CONFIRMED, ReviewDecision.CORRECTED}:
        incident.status = IncidentStatus.VERIFIED
        incident.public_verification_status = PublicVerificationState.HUMAN_VERIFIED

    review = IncidentReview(
        incident_id=incident.id,
        reviewer_id=principal.user_id,
        ai_recommendation=None,
        decision=payload.decision,
        category_correction=payload.category_correction,
        severity_correction=payload.severity_correction,
        evidence_notes=payload.evidence_notes,
        verification_result=payload.verification_result,
        policy_version=ConsequenceAwareReviewPolicy.version,
    )
    session.add(review)
    session.add(
        IncidentEvent(
            incident_id=incident.id,
            event_type="human_review",
            previous_state=previous["status"],
            new_state=incident.status.value,
            actor_user_id=principal.user_id,
            actor=str(principal.user_id),
            explanation=payload.evidence_notes,
            event_metadata={"decision": payload.decision.value},
        )
    )
    _audit(
        session,
        principal,
        action="incident.review",
        resource_type="incident",
        resource_id=incident_id,
        previous=previous,
        new={
            "category": incident.canonical_category.value,
            "severity": incident.severity_score,
            "status": incident.status.value,
        },
        reason=payload.evidence_notes,
    )
    await session.flush()
    await enqueue_domain_event(
        session,
        aggregate_type="incident",
        aggregate_id=incident.id,
        event_type="incident.verified"
        if incident.status is IncidentStatus.VERIFIED
        else "incident.reviewed",
        payload={"review_id": str(review.id), "decision": payload.decision.value},
    )
    await session.commit()
    return {"review_id": str(review.id), "incident_status": incident.status.value}


@router.post("/incidents/{incident_id}/visibility", status_code=201)
async def decide_visibility(
    incident_id: str,
    payload: VisibilityDecisionCreate,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_permission(Permission.PUBLISH_INCIDENT)),
) -> dict[str, str]:
    incident = await _incident(session, incident_id, principal)
    if payload.state is PublicVisibilityState.SUPPRESSED and not principal.can(
        Permission.SUPPRESS_PUBLIC_VISIBILITY
    ):
        raise HTTPException(status_code=403, detail="Missing suppression permission")
    try:
        validate_visibility_decision(
            payload.state,
            reviewer_id=str(principal.user_id),
            reason_code=payload.reason_code,
            explanation=payload.explanation,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if (
        payload.state
        in {
            PublicVisibilityState.VERIFIED_PUBLIC,
            PublicVisibilityState.PUBLIC_ALERT,
        }
        and incident.public_verification_status is not PublicVerificationState.HUMAN_VERIFIED
    ):
        raise HTTPException(status_code=409, detail="Human verification is required")

    previous = incident.public_visibility_status
    decision = PublicVisibilityDecision(
        incident_id=incident.id,
        state=payload.state,
        reviewer_id=principal.user_id,
        reason_code=payload.reason_code,
        explanation=payload.explanation,
    )
    session.add(decision)
    incident.public_visibility_status = payload.state
    session.add(
        IncidentEvent(
            incident_id=incident.id,
            event_type="public_visibility_changed",
            previous_state=previous.value,
            new_state=payload.state.value,
            actor=str(principal.user_id),
            actor_user_id=principal.user_id,
            explanation=payload.explanation,
            event_metadata={"reason_code": payload.reason_code},
        )
    )
    _audit(
        session,
        principal,
        action="incident.visibility.change",
        resource_type="incident",
        resource_id=incident_id,
        previous={"state": previous.value},
        new={"state": payload.state.value},
        reason=payload.explanation,
    )
    await session.commit()
    return {"decision_id": str(decision.id), "state": payload.state.value}


@router.post("/incidents/{incident_id}/actions/alerts", status_code=201)
async def draft_alert(
    incident_id: str,
    payload: AlertCreate,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_permission(Permission.PUBLISH_INCIDENT)),
) -> dict[str, str]:
    incident = await _incident(session, incident_id, principal)
    alert = Alert(
        incident_id=incident.id,
        draft_text=payload.draft_text,
        generated_by=str(principal.user_id),
        approval_state=ApprovalState.PENDING,
        severity=payload.severity,
        channels=payload.channels,
        expires_at=payload.expires_at,
    )
    session.add(alert)
    await session.commit()
    return {"alert_id": str(alert.id), "approval_state": alert.approval_state.value}


@router.post("/alerts/{alert_id}/approval")
async def approve_or_publish_alert(
    alert_id: str,
    payload: ApprovalCommand,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_permission(Permission.APPROVE_ALERT)),
) -> dict[str, str]:
    result = await session.execute(
        select(Alert, Incident)
        .join(Incident, Alert.incident_id == Incident.id)
        .where(Alert.id == alert_id)
    )
    row = result.first()
    if row is None:
        raise HTTPException(status_code=404, detail="Alert not found")
    alert, incident = row
    if incident.municipality_id is None:
        raise HTTPException(status_code=409, detail="Incident has no municipality")
    try:
        assert_same_municipality(principal, incident.municipality_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    if payload.approval_state is ApprovalState.PUBLISHED:
        if alert.approval_state is not ApprovalState.APPROVED:
            raise HTTPException(status_code=409, detail="Alert must be approved before publishing")
        policy = ConsequenceAwareReviewPolicy().evaluate(
            ReviewContext(
                category=incident.canonical_category,
                ai_confidence=incident.confidence or 0,
                severity=incident.severity_score or 0,
                observation_count=incident.observation_count,
                proposes_authoritative_alert=True,
            )
        )
        try:
            assert_alert_publishable(
                PublicationContext(
                    review_requirement=policy.requirement,
                    human_verified=incident.public_verification_status
                    is PublicVerificationState.HUMAN_VERIFIED,
                    approval_state=ApprovalState.APPROVED,
                )
            )
        except PermissionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        alert.published_at = datetime.now(UTC)
        incident.public_visibility_status = PublicVisibilityState.PUBLIC_ALERT
    alert.approval_state = payload.approval_state
    alert.approved_by_user_id = principal.user_id
    _audit(
        session,
        principal,
        action="alert.approval",
        resource_type="alert",
        resource_id=alert_id,
        previous=None,
        new={"state": payload.approval_state.value},
        reason=payload.explanation,
    )
    await session.commit()
    return {"alert_id": alert_id, "approval_state": alert.approval_state.value}


@router.get("/incidents/{incident_id}/actions")
async def incident_actions(
    incident_id: str,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_permission(Permission.VIEW_AUDIT_HISTORY)),
) -> list[dict[str, Any]]:
    incident = await _incident(session, incident_id, principal)
    result = await session.execute(
        select(IncidentEvent)
        .where(IncidentEvent.incident_id == incident.id)
        .order_by(IncidentEvent.timestamp.asc())
    )
    return [
        {
            "id": str(event.id),
            "event_type": event.event_type,
            "previous_state": event.previous_state,
            "new_state": event.new_state,
            "explanation": event.explanation,
            "timestamp": event.timestamp,
            "metadata": event.event_metadata,
        }
        for event in result.scalars().all()
    ]
