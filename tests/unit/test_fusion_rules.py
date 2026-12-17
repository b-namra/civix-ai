"""Fusion behaviour when signals are missing."""

from __future__ import annotations

from datetime import UTC, datetime

from app.application.fusion import FusionCandidate, evaluate_fusion
from app.domain.enums import FusionDecision, IncidentCategory

NOW = datetime(2026, 1, 1, tzinfo=UTC)
#: Degrees of latitude per metre.
METRE = 1 / 111_195


def _report(
    metres: float = 0, category: IncidentCategory | None = IncidentCategory.POTHOLE
) -> FusionCandidate:
    return FusionCandidate(category, 27.717 + metres * METRE, 85.324, NOW)


def test_close_match_merges_without_image_or_road_signal() -> None:
    result = evaluate_fusion(_report(10), _report())
    assert result.decision is FusionDecision.SAME_INCIDENT
    assert result.score > 0.95
    assert result.factors["missing_signals"] == ["road_segment", "image"]


def test_far_match_without_image_evidence_goes_to_human() -> None:
    result = evaluate_fusion(_report(100), _report())
    assert result.decision is FusionDecision.POSSIBLE_MATCH
    assert result.requires_human_merge
    assert "too_far_to_merge_without_image_evidence" in result.reasons


def test_unknown_category_never_auto_merges() -> None:
    for category in (None, IncidentCategory.OTHER):
        result = evaluate_fusion(_report(category=category), _report(category=category))
        assert result.decision is FusionDecision.POSSIBLE_MATCH


def test_related_category_goes_to_human_and_unrelated_stays_separate() -> None:
    related = evaluate_fusion(_report(category=IncidentCategory.ROAD_DAMAGE), _report())
    unrelated = evaluate_fusion(_report(category=IncidentCategory.ILLEGAL_DUMPING), _report())
    assert related.decision is FusionDecision.POSSIBLE_MATCH
    assert unrelated.decision is FusionDecision.NEW_INCIDENT
