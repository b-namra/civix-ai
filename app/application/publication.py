"""Safety invariants for public visibility, alerts, and routing advice."""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.enums import ApprovalState, PublicVisibilityState, ReviewRequirement


@dataclass(frozen=True)
class PublicationContext:
    review_requirement: ReviewRequirement
    human_verified: bool
    approval_state: ApprovalState


def validate_visibility_decision(
    state: PublicVisibilityState,
    *,
    reviewer_id: str | None,
    reason_code: str | None,
    explanation: str | None,
) -> None:
    if state is PublicVisibilityState.SUPPRESSED and (
        not reviewer_id or not reason_code or not explanation or not explanation.strip()
    ):
        raise ValueError("Suppression requires reviewer, reason code, and explanation")


def assert_authoritative_publication_allowed(context: PublicationContext) -> None:
    if context.review_requirement is not ReviewRequirement.NONE and not context.human_verified:
        raise PermissionError("Required human verification has not been completed")
    if context.approval_state is not ApprovalState.APPROVED:
        raise PermissionError("Supervisor approval is required before publication")


def assert_alert_publishable(context: PublicationContext) -> None:
    assert_authoritative_publication_allowed(context)


def assert_routing_action_publishable(context: PublicationContext) -> None:
    assert_authoritative_publication_allowed(context)


__all__ = [
    "PublicationContext",
    "assert_alert_publishable",
    "assert_authoritative_publication_allowed",
    "assert_routing_action_publishable",
    "validate_visibility_decision",
]
