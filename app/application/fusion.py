"""Explainable first-generation observation/incident fusion engine."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime

from app.domain.enums import FusionDecision, IncidentCategory


@dataclass(frozen=True)
class FusionThresholds:
    same_incident_score: float = 0.78
    possible_match_score: float = 0.48
    max_distance_m: float = 250.0
    max_time_hours: float = 48.0
    category_weight: float = 0.30
    distance_weight: float = 0.30
    time_weight: float = 0.18
    road_segment_weight: float = 0.12
    embedding_weight: float = 0.10
    version: str = "fusion-rules-v1"


@dataclass(frozen=True)
class FusionCandidate:
    category: IncidentCategory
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
    factors: dict[str, float | bool | None]
    requires_human_merge: bool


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
    config = thresholds or FusionThresholds()
    distance_m = _haversine_m(observation, incident)
    time_hours = abs((observation.observed_at - incident.observed_at).total_seconds()) / 3600
    category_match = observation.category is incident.category
    distance_similarity = max(0.0, 1 - distance_m / config.max_distance_m)
    time_similarity = max(0.0, 1 - time_hours / config.max_time_hours)
    road_match = bool(
        observation.road_segment_id
        and incident.road_segment_id
        and observation.road_segment_id == incident.road_segment_id
    )
    embedding = max(0.0, min(1.0, observation.embedding_similarity or 0.0))
    score = (
        config.category_weight * float(category_match)
        + config.distance_weight * distance_similarity
        + config.time_weight * time_similarity
        + config.road_segment_weight * float(road_match)
        + config.embedding_weight * embedding
    )
    score = round(max(0.0, min(1.0, score)), 4)

    if score >= config.same_incident_score and category_match:
        decision = FusionDecision.SAME_INCIDENT
    elif score >= config.possible_match_score:
        decision = FusionDecision.POSSIBLE_MATCH
    else:
        decision = FusionDecision.NEW_INCIDENT

    # Ambiguous high-impact evidence is never automatically merged.
    requires_human_merge = high_impact and decision is FusionDecision.POSSIBLE_MATCH
    return FusionResult(
        decision=decision,
        score=score,
        score_version=config.version,
        factors={
            "category_match": category_match,
            "distance_m": round(distance_m, 2),
            "distance_similarity": round(distance_similarity, 4),
            "time_hours": round(time_hours, 2),
            "time_similarity": round(time_similarity, 4),
            "road_segment_match": road_match,
            "embedding_similarity": observation.embedding_similarity,
        },
        requires_human_merge=requires_human_merge,
    )


__all__ = ["FusionCandidate", "FusionResult", "FusionThresholds", "evaluate_fusion"]
