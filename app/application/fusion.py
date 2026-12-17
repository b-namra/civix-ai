"""Explainable first-generation observation/incident fusion engine.

The score is a weighted mean over the signals that actually exist. A missing
signal (no photo, no road match, no category) is left out of both the numerator
and the denominator, so it neither rewards nor punishes a match. Auto-merging
needs more than a high score: see :func:`evaluate_fusion`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.domain.enums import FusionDecision, IncidentCategory


@dataclass(frozen=True)
class FusionThresholds:
    same_incident_score: float = 0.78
    possible_match_score: float = 0.48
    max_distance_m: float = 250.0
    max_time_hours: float = 48.0
    #: Without image evidence, reports further apart than this are never
    #: auto-merged. A policy choice for urban GPS error, not a calibrated value.
    auto_merge_distance_m: float = 40.0
    corroborating_similarity: float = 0.80
    category_weight: float = 0.30
    distance_weight: float = 0.30
    time_weight: float = 0.18
    road_segment_weight: float = 0.12
    embedding_weight: float = 0.10
    version: str = "fusion-rules-v2"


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
    category, and either very close positions or strong image similarity.
    Anything uncertain is ``POSSIBLE_MATCH`` and must be decided by a human.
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
        if distance_m > config.auto_merge_distance_m and not image_corroborates:
            blockers.append("too_far_to_merge_without_image_evidence")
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
            "high_impact": high_impact,
        },
        # Every ambiguous case needs a person, high impact or not.
        requires_human_merge=decision is FusionDecision.POSSIBLE_MATCH,
        reasons=tuple(reasons),
    )


__all__ = [
    "RELATED_CATEGORIES",
    "FusionCandidate",
    "FusionResult",
    "FusionThresholds",
    "evaluate_fusion",
]
