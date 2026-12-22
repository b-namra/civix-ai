"""Merge limits come from rules.Params, a learned matcher can plug in, and office fallbacks."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from app.application import fusion
from app.application.fusion import (
    FusionCandidate,
    FusionThresholds,
    evaluate_fusion,
    merge_rules,
    set_matcher,
)
from app.application.offices import (
    MUNICIPALITY,
    WARD_OFFICE,
    office_table,
    suggest_office,
    ward_office,
)
from app.domain.enums import FusionDecision, IncidentCategory
from app.roadevidence.rules import DEFAULT_PARAMS, Params

NOW = datetime(2026, 1, 1, tzinfo=UTC)
METRE = 1 / 111_195


def _at(metres: float, category: IncidentCategory, hours: float = 0, road: str | None = None):
    return FusionCandidate(
        category, 27.717 + metres * METRE, 85.324, NOW + timedelta(hours=hours), road
    )


@pytest.fixture(autouse=True)
def _no_matcher() -> Iterator[None]:
    set_matcher(None)
    yield
    set_matcher(None)


def test_the_defaults_come_from_params() -> None:
    rules = merge_rules()
    assert (
        rules[IncidentCategory.POTHOLE].auto_merge_distance_m
        == DEFAULT_PARAMS.merge_distance_point_m
    )
    assert (
        rules[IncidentCategory.FLOOD].auto_merge_distance_m == DEFAULT_PARAMS.merge_distance_area_m
    )
    assert FusionThresholds().max_time_hours == 48
    assert FusionThresholds().max_distance_m == DEFAULT_PARAMS.merge_search_radius_m
    assert IncidentCategory.OTHER not in rules  # never merges on its own
    # Garbage merges like dumping: an object, one bin or heap.
    assert rules[IncidentCategory.GARBAGE] == rules[IncidentCategory.ILLEGAL_DUMPING]
    assert rules[IncidentCategory.GARBAGE].auto_merge_distance_m == (
        DEFAULT_PARAMS.merge_distance_object_m
    )


def test_changing_params_changes_what_merges() -> None:
    flood = IncidentCategory.FLOOD
    near, far = _at(0, flood), _at(60, flood)
    assert evaluate_fusion(far, near).decision is not FusionDecision.SAME_INCIDENT
    wider = merge_rules(Params(merge_distance_area_m=80.0, merge_search_radius_m=250.0))
    assert evaluate_fusion(far, near, thresholds=FusionThresholds(merge_rules=wider)).decision is (
        FusionDecision.SAME_INCIDENT
    )


def test_reports_outside_the_time_window_never_merge() -> None:
    flood = IncidentCategory.FLOOD
    result = evaluate_fusion(_at(0, flood, hours=49), _at(0, flood))
    assert result.decision is FusionDecision.NEW_INCIDENT
    assert "outside_distance_or_time_window" in result.reasons


class FakeMatcher:
    version = "fake-1"

    def __init__(self, score: float | None) -> None:
        self.score = score
        self.calls = 0

    def similarity(self, report: FusionCandidate, incident: FusionCandidate) -> float | None:
        self.calls += 1
        return self.score


def test_a_learned_matcher_counts_as_one_signal_and_never_merges_alone() -> None:
    pothole = IncidentCategory.POTHOLE
    report, incident = _at(3, pothole), _at(0, pothole)
    # Rules only: a point problem with no road or photo match goes to a person.
    assert evaluate_fusion(report, incident).decision is FusionDecision.POSSIBLE_MATCH

    sure = FakeMatcher(0.95)
    set_matcher(sure)
    result = evaluate_fusion(report, incident)
    assert result.decision is FusionDecision.SAME_INCIDENT
    assert result.factors["similarity_source"] == "matcher:fake-1" and sure.calls == 1

    set_matcher(FakeMatcher(0.1))
    assert evaluate_fusion(report, incident).decision is not FusionDecision.SAME_INCIDENT
    # Still the same category rules: a confident matcher can't merge a flood into a pothole.
    set_matcher(FakeMatcher(1.0))
    other = evaluate_fusion(_at(3, IncidentCategory.FLOOD), incident)
    assert other.decision is not FusionDecision.SAME_INCIDENT
    # With a photo score too, the matcher is still asked and folds the photo in...
    with_photo = replace(report, embedding_similarity=0.2)
    assert evaluate_fusion(with_photo, incident).factors["similarity_source"] == (
        "matcher:fake-1+image"
    )
    # ...and a strong photo still corroborates on its own, whatever the matcher says.
    set_matcher(FakeMatcher(0.1))
    strong_photo = evaluate_fusion(replace(report, embedding_similarity=0.9), incident)
    assert strong_photo.factors["corroborated"] is True
    set_matcher(None)
    assert evaluate_fusion(with_photo, incident).factors["similarity_source"] == "image"


matcher = FakeMatcher(0.9)  # loaded by name in the next test


def test_a_matcher_is_loaded_by_name_and_refuses_the_wrong_shape() -> None:
    loaded = fusion.load_matcher(f"{__name__}:matcher")
    assert loaded is matcher and fusion.get_matcher() is matcher
    assert fusion.load_matcher(None) is None and fusion.get_matcher() is None
    with pytest.raises(TypeError):
        fusion.load_matcher(f"{__name__}:NOW")


def test_a_category_without_a_rule_goes_to_the_municipal_office() -> None:
    table = office_table()
    gappy = replace(table, categories={})
    suggestion = suggest_office(gappy, category=IncidentCategory.POTHOLE)
    assert suggestion.office.key == MUNICIPALITY and "No rule" in suggestion.basis


def test_the_ward_office_is_named_for_its_ward() -> None:
    office = ward_office(office_table(), "12")
    assert office.key == WARD_OFFICE
    assert office.name_en == "Ward Office, ward 12"
    assert office.name_ne.endswith("वडा नं. १२")
