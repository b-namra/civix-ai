"""Safety and reasoning tests for the canonical Civix backend core."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.application.ai_contract import AIAnalysisResult
from app.application.core_schemas import (
    IncidentAssignmentCreate,
    IncidentResolutionCreate,
    VisibilityDecisionCreate,
)
from app.application.fusion import FusionCandidate, evaluate_fusion
from app.application.publication import (
    PublicationContext,
    assert_alert_publishable,
    assert_routing_action_publishable,
    validate_visibility_decision,
)
from app.application.review_policy import ConsequenceAwareReviewPolicy, ReviewContext
from app.application.scoring import (
    ImpactFeatures,
    PriorityFeatures,
    RuleBasedScorer,
    civic_pressure,
)
from app.application.staleness import evaluate_staleness
from app.domain.base import Base
from app.domain.enums import (
    ApprovalState,
    FusionDecision,
    IncidentCategory,
    IncidentStatus,
    PublicVisibilityState,
    ReviewRequirement,
    UserRole,
)
from app.security.rbac import Permission, Principal, assert_same_municipality, has_permission
from app.services.workflows import workflow_for


def _candidate(
    *,
    category: IncidentCategory = IncidentCategory.POTHOLE,
    latitude: float = 27.717,
    longitude: float = 85.324,
    hours_ago: float = 0,
    road: str | None = "osm-1",
    embedding: float | None = 0.9,
) -> FusionCandidate:
    return FusionCandidate(
        category=category,
        latitude=latitude,
        longitude=longitude,
        observed_at=datetime.now(UTC) - timedelta(hours=hours_ago),
        road_segment_id=road,
        embedding_similarity=embedding,
    )


def test_observation_incident_are_distinct_with_reversible_link_table() -> None:
    assert "observations" in Base.metadata.tables
    assert "incidents" in Base.metadata.tables
    link = Base.metadata.tables["incident_observations"]
    assert set(link.primary_key.columns.keys()) == {"incident_id", "observation_id"}
    assert "explanation" in link.columns


def test_fusion_same_incident_is_explained() -> None:
    result = evaluate_fusion(_candidate(), _candidate(hours_ago=1))
    assert result.decision is FusionDecision.SAME_INCIDENT
    assert result.factors["category_match"] is True
    assert result.score_version == "fusion-rules-v1"


def test_fusion_distant_observation_is_new_incident() -> None:
    result = evaluate_fusion(
        _candidate(),
        _candidate(
            latitude=27.75,
            longitude=85.39,
            hours_ago=96,
            road=None,
            embedding=0,
        ),
    )
    assert result.decision is FusionDecision.NEW_INCIDENT


def test_ambiguous_high_impact_merge_requires_human() -> None:
    result = evaluate_fusion(
        _candidate(category=IncidentCategory.FLOOD, embedding=0),
        _candidate(
            category=IncidentCategory.FLOOD,
            longitude=85.3258,
            hours_ago=20,
            road=None,
            embedding=0,
        ),
        high_impact=True,
    )
    assert result.decision is FusionDecision.POSSIBLE_MATCH
    assert result.requires_human_merge


def test_severe_sinkhole_requires_human_verification() -> None:
    decision = ConsequenceAwareReviewPolicy().evaluate(
        ReviewContext(
            category=IncidentCategory.SINKHOLE,
            ai_confidence=0.95,
            severity=0.9,
            observation_count=3,
            source_trust=0.9,
        )
    )
    assert decision.requirement is ReviewRequirement.HUMAN_VERIFICATION
    assert not decision.authoritative_publication_allowed


def test_authoritative_alert_and_reroute_require_approval_and_verification() -> None:
    pending = PublicationContext(
        ReviewRequirement.SUPERVISOR_APPROVAL,
        human_verified=False,
        approval_state=ApprovalState.PENDING,
    )
    with pytest.raises(PermissionError):
        assert_alert_publishable(pending)
    with pytest.raises(PermissionError):
        assert_routing_action_publishable(pending)

    approved = PublicationContext(
        ReviewRequirement.SUPERVISOR_APPROVAL,
        human_verified=True,
        approval_state=ApprovalState.APPROVED,
    )
    assert_alert_publishable(approved)
    assert_routing_action_publishable(approved)


def test_suppression_reason_is_enforced_at_contract_and_domain_boundary() -> None:
    with pytest.raises(ValidationError):
        VisibilityDecisionCreate(state=PublicVisibilityState.SUPPRESSED)
    with pytest.raises(ValueError):
        validate_visibility_decision(
            PublicVisibilityState.SUPPRESSED,
            reviewer_id="reviewer",
            reason_code=None,
            explanation="because",
        )


def test_rbac_and_tenant_scope_are_server_side_rules() -> None:
    assert not has_permission(UserRole.CITIZEN, Permission.VERIFY_INCIDENT)
    assert has_permission(UserRole.MUNICIPAL_REVIEWER, Permission.VERIFY_INCIDENT)
    municipality = uuid4()
    principal = Principal(uuid4(), UserRole.MUNICIPAL_REVIEWER, municipality)
    assert principal.can(Permission.ALTER_CLASSIFICATION)
    with pytest.raises(PermissionError):
        assert_same_municipality(principal, uuid4())


def test_stale_incident_decays_and_requests_reverification() -> None:
    now = datetime.now(UTC)
    result = evaluate_staleness(now - timedelta(hours=96), 0.8, now=now)
    assert result.confidence == pytest.approx(0.2)
    assert result.request_reverification
    assert not result.prominent


def test_rule_scores_keep_severity_impact_priority_separate() -> None:
    scorer = RuleBasedScorer()
    impact = scorer.impact(ImpactFeatures(0.9, 0.7, 0.8, 0.6, 0.4, 0.3))
    priority = scorer.priority(PriorityFeatures(impact.score, 0.8, 0.9))
    pressure = civic_pressure(
        severity=0.9,
        impact=impact.score,
        confidence=0.8,
        recency=1.0,
        verification=1.0,
        road_disruption=0.7,
    )
    assert impact.method == "explicit_rule_baseline"
    assert 0 < priority.score <= 1
    assert pressure.components["road_disruption"] == 0.7


def test_ai_contract_does_not_fabricate_optional_outputs() -> None:
    result = AIAnalysisResult(
        model_version="yolo-nepal-v0",
        input_media_hash="a" * 64,
        inference_timestamp=datetime.now(UTC),
    )
    assert result.predicted_class is None
    assert result.visual_severity is None
    assert result.detections == []


def test_workflows_make_human_boundaries_explicit() -> None:
    critical = workflow_for("incident.critical_candidate")
    road = workflow_for("road.disruption_verified")
    assert any(step.requires_human for step in critical)
    assert any(step.name == "request_routing_approval" and step.requires_human for step in road)


def test_assignment_and_resolution_commands_require_operational_evidence() -> None:
    with pytest.raises(ValidationError):
        IncidentAssignmentCreate(team="", due_at=datetime.now(UTC), notes="")
    with pytest.raises(ValidationError):
        IncidentResolutionCreate(resolution_type="CLEARED", notes="")
    assert IncidentStatus.IN_PROGRESS.can_transition_to(IncidentStatus.RESOLVED)
    assert not IncidentStatus.UNVERIFIED.can_transition_to(IncidentStatus.RESOLVED)
