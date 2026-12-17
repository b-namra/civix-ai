"""Fusion behaviour when signals are missing."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.application.fusion import FusionCandidate, evaluate_fusion
from app.domain.enums import FusionDecision, IncidentCategory

NOW = datetime(2026, 1, 1, tzinfo=UTC)
#: Degrees of latitude per metre.
METRE = 1 / 111_195


def _report(
    metres: float = 0,
    category: IncidentCategory | None = IncidentCategory.POTHOLE,
    road: str | None = None,
    similarity: float | None = None,
) -> FusionCandidate:
    return FusionCandidate(category, 27.717 + metres * METRE, 85.324, NOW, road, similarity)


@pytest.mark.parametrize(
    ("category", "metres", "merges"),
    [
        (IncidentCategory.POTHOLE, 4, True),
        (IncidentCategory.POTHOLE, 7, False),
        (IncidentCategory.ILLEGAL_DUMPING, 14, True),
        (IncidentCategory.ILLEGAL_DUMPING, 18, False),
        (IncidentCategory.WATERLOGGING, 38, True),
        (IncidentCategory.FLOOD, 38, True),
        (IncidentCategory.FLOOD, 45, False),
    ],
)
def test_merge_distance_depends_on_category(
    category: IncidentCategory, metres: float, merges: bool
) -> None:
    result = evaluate_fusion(_report(metres, category, road="r1"), _report(0, category, road="r1"))
    expected = FusionDecision.SAME_INCIDENT if merges else FusionDecision.POSSIBLE_MATCH
    assert result.decision is expected


def test_thin_evidence_does_not_merge_point_problems() -> None:
    for road, other in ((None, None), ("r1", "r2")):
        result = evaluate_fusion(_report(1, road=road), _report(road=other))
        assert result.decision is FusionDecision.POSSIBLE_MATCH
        assert result.reasons == ("thin_evidence_for_point_problem",)


def test_signals_used_are_recorded() -> None:
    result = evaluate_fusion(_report(1), _report())
    assert result.factors["signals_used"] == ["category", "distance", "time"]
    assert result.factors["signal_count"] == 3


def test_matching_photos_allow_a_merge_beyond_the_distance() -> None:
    result = evaluate_fusion(_report(30, similarity=0.95), _report())
    assert result.decision is FusionDecision.SAME_INCIDENT


def test_unknown_category_never_auto_merges() -> None:
    for category in (None, IncidentCategory.OTHER):
        result = evaluate_fusion(
            _report(category=category, road="r1"), _report(category=category, road="r1")
        )
        assert result.decision is FusionDecision.POSSIBLE_MATCH


def test_related_category_goes_to_human_and_unrelated_stays_separate() -> None:
    related = evaluate_fusion(_report(category=IncidentCategory.ROAD_DAMAGE), _report())
    unrelated = evaluate_fusion(_report(category=IncidentCategory.ILLEGAL_DUMPING), _report())
    assert related.decision is FusionDecision.POSSIBLE_MATCH
    assert unrelated.decision is FusionDecision.NEW_INCIDENT
