"""Central consequence-aware human-review policy engine."""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.enums import IncidentCategory, ReviewRequirement


@dataclass(frozen=True)
class ReviewContext:
    category: IncidentCategory
    #: ``None`` means unknown: no evidence yet, never zero and never guessed.
    ai_confidence: float | None
    severity: float | None
    affected_road_class: str | None = None
    predicted_exposure: float = 0.0
    critical_infrastructure_proximity_m: float | None = None
    observation_count: int = 1
    source_trust: float = 0.5
    proposes_authoritative_alert: bool = False
    proposes_road_closure: bool = False
    proposes_authoritative_reroute: bool = False


@dataclass(frozen=True)
class ReviewPolicyDecision:
    requirement: ReviewRequirement
    reasons: tuple[str, ...]
    policy_version: str
    authoritative_publication_allowed: bool


class ConsequenceAwareReviewPolicy:
    version = "consequence-policy-v1"
    high_consequence_categories = frozenset(
        {IncidentCategory.FLOOD, IncidentCategory.LANDSLIDE, IncidentCategory.SINKHOLE}
    )
    primary_road_classes = frozenset({"motorway", "trunk", "primary"})

    def evaluate(self, context: ReviewContext) -> ReviewPolicyDecision:
        reasons: list[str] = []
        requirement = ReviewRequirement.NONE

        # Unknown values never satisfy an escalation threshold; they are
        # handled explicitly below so that "unknown" cannot read as "harmless".
        severity = context.severity if context.severity is not None else 0.0

        authoritative_action = (
            context.proposes_authoritative_alert
            or context.proposes_road_closure
            or context.proposes_authoritative_reroute
        )
        if authoritative_action:
            requirement = ReviewRequirement.SUPERVISOR_APPROVAL
            reasons.append("authoritative_public_consequence")
        elif context.category in self.high_consequence_categories and context.severity is None:
            requirement = ReviewRequirement.HUMAN_VERIFICATION
            reasons.append("severity_unknown_high_consequence_category")
        elif context.category in self.high_consequence_categories and severity >= 0.6:
            requirement = ReviewRequirement.HUMAN_VERIFICATION
            reasons.append("high_consequence_category")
        elif context.affected_road_class in self.primary_road_classes and severity >= 0.5:
            requirement = ReviewRequirement.HUMAN_VERIFICATION
            reasons.append("primary_road_disruption")
        elif (
            context.critical_infrastructure_proximity_m is not None
            and context.critical_infrastructure_proximity_m <= 500
            and severity >= 0.5
        ):
            requirement = ReviewRequirement.HUMAN_VERIFICATION
            reasons.append("critical_infrastructure_proximity")
        elif (
            context.ai_confidence is None
            or context.ai_confidence < 0.70
            or context.source_trust < 0.45
        ):
            requirement = ReviewRequirement.VISIBILITY_REVIEW
            reasons.append("insufficient_evidence_confidence")
        elif context.predicted_exposure >= 0.75:
            requirement = ReviewRequirement.HUMAN_VERIFICATION
            reasons.append("high_predicted_exposure")

        if context.severity is None:
            if requirement is ReviewRequirement.NONE:
                requirement = ReviewRequirement.VISIBILITY_REVIEW
            reasons.append("severity_unknown")

        if context.observation_count < 2 and severity >= 0.7:
            if requirement in {ReviewRequirement.NONE, ReviewRequirement.VISIBILITY_REVIEW}:
                requirement = ReviewRequirement.HUMAN_VERIFICATION
            reasons.append("high_severity_single_observation")

        return ReviewPolicyDecision(
            requirement=requirement,
            reasons=tuple(reasons),
            policy_version=self.version,
            authoritative_publication_allowed=requirement is ReviewRequirement.NONE,
        )


__all__ = ["ConsequenceAwareReviewPolicy", "ReviewContext", "ReviewPolicyDecision"]
