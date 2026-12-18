"""Municipal command API with RBAC, review, visibility, and audit invariants."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.core_schemas import (
    AlertCreate,
    ApprovalCommand,
    IncidentAssignmentCreate,
    IncidentResolutionCreate,
    IncidentReviewCreate,
    StartWorkCreate,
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
    IncidentObservation,
    IncidentReview,
    MediaAsset,
    ObservationMedia,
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
from app.services import lifecycle
from app.services.workflows import enqueue_domain_event

router = APIRouter(tags=["municipal-operations"])

#: States in which a human review is what moves the incident on to VERIFIED.
_AWAITING_VERIFICATION = frozenset(
    {IncidentStatus.DETECTED, IncidentStatus.UNVERIFIED, IncidentStatus.REOPENED}
)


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
    if incident.status is IncidentStatus.DISMISSED:
        raise HTTPException(status_code=409, detail="A dismissed incident cannot be reviewed")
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
        # Only an incident still waiting for verification moves to VERIFIED. One that is
        # further along (assigned, in progress, resolved) keeps its status; the review is
        # still recorded.
        if incident.status in _AWAITING_VERIFICATION:
            try:
                lifecycle.move(incident, IncidentStatus.VERIFIED)
            except lifecycle.IllegalTransition as exc:  # pragma: no cover - guarded above
                raise HTTPException(status_code=409, detail=str(exc)) from exc
        if incident.status is IncidentStatus.VERIFIED:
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


@router.post("/incidents/{incident_id}/assignment")
async def assign_incident(
    incident_id: str,
    payload: IncidentAssignmentCreate,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_permission(Permission.ASSIGN_INCIDENT)),
) -> dict[str, str]:
    incident = await _incident(session, incident_id, principal)
    previous = incident.status
    try:
        # VERIFIED must be acknowledged first; ASSIGNED may be reassigned to another team.
        if incident.status is IncidentStatus.VERIFIED:
            lifecycle.move(incident, IncidentStatus.ACKNOWLEDGED)
            lifecycle.record(
                session,
                incident,
                event_type="incident_acknowledged",
                previous_state=IncidentStatus.VERIFIED.value,
                new_state=IncidentStatus.ACKNOWLEDGED.value,
                actor_user_id=principal.user_id,
                explanation="Acknowledged during response assignment",
            )
        if incident.status is not IncidentStatus.ASSIGNED:
            before_assign = incident.status
            lifecycle.move(incident, IncidentStatus.ASSIGNED)
        else:
            before_assign = IncidentStatus.ASSIGNED
    except lifecycle.IllegalTransition as exc:
        raise HTTPException(status_code=409, detail="Incident is not ready for assignment") from exc
    incident.operational_status = "ASSIGNED"
    incident.assigned_entity = payload.team
    if payload.priority is not None:
        incident.priority_score = payload.priority
    lifecycle.record(
        session,
        incident,
        event_type="incident_assigned",
        previous_state=before_assign.value,
        new_state=IncidentStatus.ASSIGNED.value,
        actor_user_id=principal.user_id,
        explanation=payload.notes,
        metadata={"team": payload.team, "due_at": payload.due_at.isoformat()},
    )
    _audit(
        session,
        principal,
        action="incident.assign",
        resource_type="incident",
        resource_id=incident_id,
        previous={"status": previous.value},
        new={"status": incident.status.value, "team": payload.team},
        reason=payload.notes,
    )
    await enqueue_domain_event(
        session,
        aggregate_type="incident",
        aggregate_id=incident.id,
        event_type="incident.assigned",
        payload={"team": payload.team, "due_at": payload.due_at.isoformat()},
    )
    await session.commit()
    return {
        "incident_id": incident_id,
        "status": incident.status.value,
        "assigned_team": payload.team,
    }


@router.post("/incidents/{incident_id}/start-work")
async def start_work(
    incident_id: str,
    payload: StartWorkCreate,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_permission(Permission.RESOLVE_INCIDENT)),
) -> dict[str, str]:
    """ASSIGNED -> IN_PROGRESS. Without this step an incident can never be resolved."""
    incident = await _incident(session, incident_id, principal)
    if incident.status is not IncidentStatus.ASSIGNED:
        raise HTTPException(status_code=409, detail="Only an assigned incident can be started")
    try:
        previous = lifecycle.move(incident, IncidentStatus.IN_PROGRESS)
    except lifecycle.IllegalTransition as exc:  # pragma: no cover - guarded above
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    incident.operational_status = "IN_PROGRESS"
    lifecycle.record(
        session,
        incident,
        event_type="work_started",
        previous_state=previous.value,
        new_state=IncidentStatus.IN_PROGRESS.value,
        actor_user_id=principal.user_id,
        explanation=payload.notes,
    )
    _audit(
        session,
        principal,
        action="incident.start_work",
        resource_type="incident",
        resource_id=incident_id,
        previous={"status": previous.value},
        new={"status": IncidentStatus.IN_PROGRESS.value},
        reason=payload.notes,
    )
    await enqueue_domain_event(
        session,
        aggregate_type="incident",
        aggregate_id=incident.id,
        event_type="incident.work_started",
        payload={},
    )
    await session.commit()
    return {"incident_id": incident_id, "status": incident.status.value}


async def _check_after_photo(session: AsyncSession, incident: Incident, asset_id: UUID) -> None:
    if await session.get(MediaAsset, asset_id) is None:
        raise HTTPException(status_code=422, detail="Unknown after-photo")
    used_in_reports = await session.scalar(
        select(ObservationMedia.media_asset_id)
        .join(
            IncidentObservation,
            IncidentObservation.observation_id == ObservationMedia.observation_id,
        )
        .where(
            IncidentObservation.incident_id == incident.id,
            ObservationMedia.media_asset_id == asset_id,
        )
    )
    if used_in_reports is not None:
        raise HTTPException(
            status_code=422, detail="The after-photo must be a new photo, not one from the reports"
        )


@router.post("/incidents/{incident_id}/resolution")
async def resolve_incident(
    incident_id: str,
    payload: IncidentResolutionCreate,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_permission(Permission.RESOLVE_INCIDENT)),
) -> dict[str, str]:
    incident = await _incident(session, incident_id, principal)
    if incident.status is not IncidentStatus.IN_PROGRESS:
        raise HTTPException(status_code=409, detail="Only an in-progress incident can be resolved")
    await _check_after_photo(session, incident, payload.after_photo_media_asset_id)
    previous = incident.status
    lifecycle.move(incident, IncidentStatus.RESOLVED)
    now = datetime.now(UTC)
    confirm_until = now + lifecycle.CONFIRMATION_WINDOW
    incident.operational_status = "RESOLVED_PENDING_COMMUNITY_CONFIRMATION"
    incident.resolved_at = now
    incident.public_verification_status = PublicVerificationState.RESOLUTION_PENDING
    if incident.public_visibility_status not in {
        PublicVisibilityState.PRIVATE_REVIEW,
        PublicVisibilityState.SUPPRESSED,
    }:
        incident.public_visibility_status = PublicVisibilityState.RESOLVED_PUBLIC
    lifecycle.record(
        session,
        incident,
        event_type="incident_resolved",
        previous_state=previous.value,
        new_state=IncidentStatus.RESOLVED.value,
        actor_user_id=principal.user_id,
        explanation=payload.notes,
        metadata={
            "resolution_type": payload.resolution_type,
            "after_photo_media_asset_id": str(payload.after_photo_media_asset_id),
            "evidence_media_asset_ids": [str(value) for value in payload.evidence_media_asset_ids],
            "community_confirmation_requested": True,
            "confirm_until": confirm_until.isoformat(),
        },
    )
    _audit(
        session,
        principal,
        action="incident.resolve",
        resource_type="incident",
        resource_id=incident_id,
        previous={"status": previous.value},
        new={"status": IncidentStatus.RESOLVED.value, "resolution_type": payload.resolution_type},
        reason=payload.notes,
    )
    await enqueue_domain_event(
        session,
        aggregate_type="incident",
        aggregate_id=incident.id,
        event_type="incident.resolved",
        payload={
            "resolution_type": payload.resolution_type,
            "request_community_confirmation": True,
        },
    )
    await session.commit()
    return {
        "incident_id": incident_id,
        "status": incident.status.value,
        "public_verification": incident.public_verification_status.value,
        "reporter_can_respond_until": confirm_until.isoformat(),
    }


@router.post("/incidents/{incident_id}/reopen")
async def reopen_incident(
    incident_id: str,
    payload: ApprovalCommand,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_permission(Permission.REOPEN_INCIDENT)),
) -> dict[str, str]:
    incident = await _incident(session, incident_id, principal)
    try:
        await lifecycle.reopen(
            session,
            incident,
            actor_user_id=principal.user_id,
            reason=payload.explanation,
            operational_status="REOPENED_FROM_CONTRADICTING_EVIDENCE",
        )
    except lifecycle.IllegalTransition as exc:
        raise HTTPException(
            status_code=409, detail="Only a resolved incident can be reopened"
        ) from exc
    await session.commit()
    return {"incident_id": incident_id, "status": incident.status.value}
