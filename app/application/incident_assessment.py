"""Severity, priority and review state for an incident, without invented inputs.

The existing rules (:class:`RuleBasedScorer`, the review policy) consume
severity; nothing derives it from a citizen's words. It stays unknown until a
photo model or a human reviewer supplies it, and priority stays unknown until
every input of the scoring rule exists. Confidence is kept separate and is not
derived from severity or from the number of reports.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.application.review_policy import ConsequenceAwareReviewPolicy, ReviewContext
from app.application.scoring import ImpactFeatures, PriorityFeatures, RuleBasedScorer
from app.domain.enums import IncidentCategory


@dataclass(frozen=True)
class AssessmentInputs:
    category: IncidentCategory
    observation_count: int
    severity: float | None = None
    confidence: float | None = None
    urgency: float | None = None
    exposure: float | None = None
    location_criticality: float | None = None
    road_network_disruption: float | None = None
    persistence: float | None = None
    recurrence: float | None = None
    road_class: str | None = None


@dataclass(frozen=True)
class Assessment:
    impact_score: float | None
    priority_score: float | None
    #: JSON-safe record of what was known, unknown and decided.
    record: dict[str, Any]


def assess(inputs: AssessmentInputs) -> Assessment:
    scorer = RuleBasedScorer()

    impact_values = {name: getattr(inputs, name) for name in scorer.impact_weights}
    impact_missing = [name for name, value in impact_values.items() if value is None]
    impact = None
    if not impact_missing:
        impact = scorer.impact(ImpactFeatures(**impact_values)).score

    priority_values = {"impact": impact, "confidence": inputs.confidence, "urgency": inputs.urgency}
    priority_missing = [name for name, value in priority_values.items() if value is None]
    priority = None
    if not priority_missing:
        priority = scorer.priority(PriorityFeatures(**priority_values)).score

    review = ConsequenceAwareReviewPolicy().evaluate(
        ReviewContext(
            category=inputs.category,
            ai_confidence=inputs.confidence,
            severity=inputs.severity,
            affected_road_class=inputs.road_class,
            observation_count=inputs.observation_count,
        )
    )
    unknown = lambda value: "unknown" if value is None else value  # noqa: E731
    return Assessment(
        impact_score=impact,
        priority_score=priority,
        record={
            "severity": unknown(inputs.severity),
            "confidence": unknown(inputs.confidence),
            "impact": unknown(impact),
            "impact_missing_inputs": impact_missing,
            "priority": unknown(priority),
            "priority_missing_inputs": priority_missing,
            "scoring_version": scorer.version,
            "review_requirement": review.requirement.value,
            "review_reasons": list(review.reasons),
            "review_policy_version": review.policy_version,
        },
    )


__all__ = ["Assessment", "AssessmentInputs", "assess"]
