"""Explainable first-generation observation/incident fusion engine.

The score is a weighted mean over the signals that actually exist. A missing
signal (no photo, no road match, no category) is left out of both the numerator
and the denominator, so it neither rewards nor punishes a match. Auto-merging
needs more than a high score: see :func:`evaluate_fusion`.

How close two reports must be to merge depends on the category, see
:data:`MERGE_RULES`.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.domain.enums import FusionDecision, IncidentCategory


@dataclass(frozen=True)
class MergeRule:
    #: Reports further apart than this need a person, unless their photos match.
    auto_merge_distance_m: float
    #: A point problem is one object (a pothole), not an area (a flood). Its
    #: reports also need a matching road or photo before they auto-merge.
    is_point: bool


# UNCALIBRATED DEFAULTS. These are judgement calls, not measured values, and
# should be tuned against real reports and real GPS error. ``OTHER`` and
# unknown categories have no rule because they never auto-merge.
MERGE_RULES: Mapping[IncidentCategory, MergeRule] = {
    IncidentCategory.POTHOLE: MergeRule(5.0, is_point=True),
    IncidentCategory.ROAD_DAMAGE: MergeRule(5.0, is_point=True),
    IncidentCategory.SINKHOLE: MergeRule(5.0, is_point=True),
    IncidentCategory.INFRASTRUCTURE_DAMAGE: MergeRule(5.0, is_point=True),
    IncidentCategory.ILLEGAL_DUMPING: MergeRule(15.0, is_point=True),
    IncidentCategory.FALLEN_TREE: MergeRule(15.0, is_point=True),
    IncidentCategory.UTILITY_DISRUPTION: MergeRule(15.0, is_point=True),
    IncidentCategory.ROAD_OBSTRUCTION: MergeRule(15.0, is_point=True),
    IncidentCategory.WATERLOGGING: MergeRule(40.0, is_point=False),
    IncidentCategory.FLOOD: MergeRule(40.0, is_point=False),
    IncidentCategory.LANDSLIDE: MergeRule(40.0, is_point=False),
    IncidentCategory.CONSTRUCTION_DISRUPTION: MergeRule(40.0, is_point=False),
}


@dataclass(frozen=True)
class FusionThresholds:
    same_incident_score: float = 0.78
    possible_match_score: float = 0.48
    max_distance_m: float = 250.0
    max_time_hours: float = 48.0
    merge_rules: Mapping[IncidentCategory, MergeRule] = field(default_factory=lambda: MERGE_RULES)
    corroborating_similarity: float = 0.80
    category_weight: float = 0.30
    distance_weight: float = 0.30
    time_weight: float = 0.18
    road_segment_weight: float = 0.12
    embedding_weight: float = 0.10
    version: str = "fusion-rules-v3"


@dataclass(frozen=True)
class FusionCandidate:
    #: ``None`` or ``OTHER`` means the category is unknown.
    category: IncidentCategory | None
    latitude: float
    longitude: float
    observed_at: datetime
    road_segment_id: str | None = None
    embedding_similarity: float | None = None


@dataclass(frozen=True)
class FusionResult:
    decision: FusionDecision
    score: float
    score_version: str
    factors: dict[str, Any]
    requires_human_merge: bool
    reasons: tuple[str, ...] = ()


#: Categories a citizen could plausibly confuse when describing one problem.
RELATED_CATEGORIES: tuple[frozenset[IncidentCategory], ...] = (
    frozenset({IncidentCategory.POTHOLE, IncidentCategory.ROAD_DAMAGE, IncidentCategory.SINKHOLE}),
    frozenset({IncidentCategory.FLOOD, IncidentCategory.WATERLOGGING}),
    frozenset(
        {
            IncidentCategory.ROAD_OBSTRUCTION,
            IncidentCategory.FALLEN_TREE,
            IncidentCategory.LANDSLIDE,
            IncidentCategory.CONSTRUCTION_DISRUPTION,
        }
    ),
)


def _category_relation(a: IncidentCategory | None, b: IncidentCategory | None) -> str:
    unknown = (None, IncidentCategory.OTHER)
    if a in unknown or b in unknown:
        return "unknown"
    if a is b:
        return "same"
    if any(a in group and b in group for group in RELATED_CATEGORIES):
        return "related"
    return "unrelated"


def _haversine_m(a: FusionCandidate, b: FusionCandidate) -> float:
    radius = 6_371_000.0
    lat1, lat2 = math.radians(a.latitude), math.radians(b.latitude)
    dlat = lat2 - lat1
    dlon = math.radians(b.longitude - a.longitude)
    value = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(value))


def evaluate_fusion(
    observation: FusionCandidate,
    incident: FusionCandidate,
    *,
    high_impact: bool = False,
    thresholds: FusionThresholds | None = None,
) -> FusionResult:
    """Compare one observation with one incident.

    ``SAME_INCIDENT`` needs all of: score over the threshold, the same known
    category, positions within that category's merge distance (or strong image
    similarity), and for point problems a matching road or image. Anything
    uncertain is ``POSSIBLE_MATCH`` and must be decided by a human.
    """
    config = thresholds or FusionThresholds()
    distance_m = _haversine_m(observation, incident)
    time_hours = abs((observation.observed_at - incident.observed_at).total_seconds()) / 3600
    relation = _category_relation(observation.category, incident.category)
    distance_similarity = max(0.0, 1 - distance_m / config.max_distance_m)
    time_similarity = max(0.0, 1 - time_hours / config.max_time_hours)
    road_match: bool | None = None
    if observation.road_segment_id and incident.road_segment_id:
        road_match = observation.road_segment_id == incident.road_segment_id
    embedding: float | None = None
    if observation.embedding_similarity is not None:
        embedding = max(0.0, min(1.0, observation.embedding_similarity))

    signals: dict[str, tuple[float, float | None]] = {
        "category": (
            config.category_weight,
            None if relation == "unknown" else float(relation == "same"),
        ),
        "distance": (config.distance_weight, distance_similarity),
        "time": (config.time_weight, time_similarity),
        "road_segment": (
            config.road_segment_weight,
            None if road_match is None else float(road_match),
        ),
        "image": (config.embedding_weight, embedding),
    }
    available = [(weight, value) for weight, value in signals.values() if value is not None]
    missing = [name for name, (_, value) in signals.items() if value is None]
    total_weight = sum(weight for weight, _ in available)
    score = round(sum(weight * value for weight, value in available) / total_weight, 4)

    image_corroborates = embedding is not None and embedding >= config.corroborating_similarity
    # Category, distance and time exist for every comparable pair, so on their
    # own they are thin evidence. Only an agreeing road or photo adds to them.
    corroborated = road_match is True or image_corroborates
    signals_used = [name for name, (_, value) in signals.items() if value is not None]
    rule = None
    if relation == "same" and observation.category is not None:
        rule = config.merge_rules.get(observation.category)
    reasons: list[str] = []
    if distance_m > config.max_distance_m or time_hours > config.max_time_hours:
        decision = FusionDecision.NEW_INCIDENT
        reasons.append("outside_distance_or_time_window")
    elif relation == "unrelated":
        decision = FusionDecision.NEW_INCIDENT
        reasons.append("unrelated_categories")
    elif score < config.possible_match_score:
        decision = FusionDecision.NEW_INCIDENT
        reasons.append("score_below_possible_match")
    else:
        blockers: list[str] = []
        if score < config.same_incident_score:
            blockers.append("score_below_merge_threshold")
        if relation != "same":
            blockers.append(f"category_{relation}")
        if rule is not None:
            if distance_m > rule.auto_merge_distance_m and not image_corroborates:
                blockers.append("too_far_to_merge_without_image_evidence")
            if rule.is_point and not corroborated:
                blockers.append("thin_evidence_for_point_problem")
        decision = FusionDecision.POSSIBLE_MATCH if blockers else FusionDecision.SAME_INCIDENT
        reasons.extend(blockers or ["same_category_close_in_space_and_time"])

    return FusionResult(
        decision=decision,
        score=score,
        score_version=config.version,
        factors={
            "category_match": relation == "same",
            "category_relation": relation,
            "distance_m": round(distance_m, 2),
            "distance_similarity": round(distance_similarity, 4),
            "time_hours": round(time_hours, 2),
            "time_similarity": round(time_similarity, 4),
            "road_segment_match": road_match,
            "embedding_similarity": embedding,
            "missing_signals": missing,
            "signals_used": signals_used,
            "signal_count": len(signals_used),
            "corroborated": corroborated,
            "auto_merge_distance_m": rule.auto_merge_distance_m if rule else None,
            "high_impact": high_impact,
        },
        # Every ambiguous case needs a person, high impact or not.
        requires_human_merge=decision is FusionDecision.POSSIBLE_MATCH,
        reasons=tuple(reasons),
    )


__all__ = [
    "MERGE_RULES",
    "RELATED_CATEGORIES",
    "FusionCandidate",
    "FusionResult",
    "FusionThresholds",
    "MergeRule",
    "evaluate_fusion",
]
