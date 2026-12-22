"""Explainable first-generation observation/incident fusion engine.

The score is a weighted mean over the signals that actually exist. A missing
signal (no photo, no road match, no category) is left out of both the numerator
and the denominator, so it neither rewards nor punishes a match. Auto-merging
needs more than a high score: see :func:`evaluate_fusion`.

How close two reports must be to merge depends on the category, see
:func:`merge_rules`; the distances and the time window are in ``rules.Params``. A
learned matcher can be plugged in through :class:`LearnedMatcher`.
"""

from __future__ import annotations

import importlib
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol, runtime_checkable

from app.domain.enums import FusionDecision, IncidentCategory
from app.roadevidence.rules import DEFAULT_PARAMS, Params


@dataclass(frozen=True)
class MergeRule:
    #: Reports further apart than this need a person, unless their photos match.
    auto_merge_distance_m: float
    #: A point problem is one object (a pothole), not an area (a flood). Its
    #: reports also need a matching road or photo before they auto-merge.
    is_point: bool


def merge_rules(params: Params = DEFAULT_PARAMS) -> Mapping[IncidentCategory, MergeRule]:
    """Merge distance per category, from ``rules.Params`` (change them there, not here).

    UNCALIBRATED DEFAULTS: judgement calls, to be tuned against real reports and real
    GPS error. ``OTHER`` and unknown categories have no rule: they never auto-merge.
    """
    point, thing, area = (
        params.merge_distance_point_m,
        params.merge_distance_object_m,
        params.merge_distance_area_m,
    )
    return {
        IncidentCategory.POTHOLE: MergeRule(point, is_point=True),
        IncidentCategory.ROAD_DAMAGE: MergeRule(point, is_point=True),
        IncidentCategory.SINKHOLE: MergeRule(point, is_point=True),
        IncidentCategory.INFRASTRUCTURE_DAMAGE: MergeRule(point, is_point=True),
        IncidentCategory.GARBAGE: MergeRule(thing, is_point=True),
        IncidentCategory.ILLEGAL_DUMPING: MergeRule(thing, is_point=True),
        IncidentCategory.FALLEN_TREE: MergeRule(thing, is_point=True),
        IncidentCategory.UTILITY_DISRUPTION: MergeRule(thing, is_point=True),
        IncidentCategory.ROAD_OBSTRUCTION: MergeRule(thing, is_point=True),
        IncidentCategory.WATERLOGGING: MergeRule(area, is_point=False),
        IncidentCategory.FLOOD: MergeRule(area, is_point=False),
        IncidentCategory.LANDSLIDE: MergeRule(area, is_point=False),
        IncidentCategory.CONSTRUCTION_DISRUPTION: MergeRule(area, is_point=False),
    }


MERGE_RULES: Mapping[IncidentCategory, MergeRule] = merge_rules()


# ---------------------------------------------------------------------- learned matcher hook


@runtime_checkable
class LearnedMatcher(Protocol):
    """A model that says how likely a report and an incident are the same problem.

    None is in the repository. One plugs in with :func:`set_matcher`, or by naming it in
    ``settings.duplicate_matcher`` (``"package.module:attribute"``). Its score (0 to 1)
    is used like photo similarity: one weighted signal among category, distance, time
    and road, and it can stand in for a matching road or photo. It never merges on its
    own: the score threshold and the category rules still apply, and anything
    uncertain still goes to a person.

    It is asked even when the pair has a photo score (``report.embedding_similarity``),
    and should fold that score into its own; a photo score of 0.80 or more still
    corroborates by itself, whatever the matcher says.
    """

    version: str

    def similarity(self, report: FusionCandidate, incident: FusionCandidate) -> float | None: ...


_matcher: LearnedMatcher | None = None
_configured = False


def set_matcher(matcher: LearnedMatcher | None) -> None:
    global _matcher, _configured
    _matcher, _configured = matcher, True


def get_matcher() -> LearnedMatcher | None:
    """The matcher in use: one set in code, or the one ``settings.duplicate_matcher`` names."""
    if not _configured:
        from app.infrastructure.config import settings

        load_matcher(settings.duplicate_matcher)
    return _matcher


def load_matcher(path: str | None) -> LearnedMatcher | None:
    """Import ``package.module:attribute`` and use it as the matcher. None or "" turns it off."""
    if not path:
        set_matcher(None)
        return None
    module_name, _, attribute = path.partition(":")
    found = getattr(importlib.import_module(module_name), attribute or "matcher")
    matcher = found() if isinstance(found, type) else found
    if not isinstance(matcher, LearnedMatcher):
        raise TypeError(f"{path} has no version and similarity(report, incident)")
    set_matcher(matcher)
    return matcher


@dataclass(frozen=True)
class FusionThresholds:
    same_incident_score: float = 0.78
    possible_match_score: float = 0.48
    max_distance_m: float = DEFAULT_PARAMS.merge_search_radius_m
    max_time_hours: float = DEFAULT_PARAMS.merge_time_window.total_seconds() / 3600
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
    #: Photo similarity of the pair, when known (the report side carries it).
    embedding_similarity: float | None = None
    #: What the people said: the report's description, or the incident's reports'.
    #: Only a learned matcher reads it.
    text: str | None = None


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
    photo: float | None = None
    if observation.embedding_similarity is not None:
        photo = max(0.0, min(1.0, observation.embedding_similarity))
    embedding, similarity_source = photo, ("image" if photo is not None else None)
    if (matcher := get_matcher()) is not None:
        learned = matcher.similarity(observation, incident)
        if learned is not None:
            embedding = max(0.0, min(1.0, float(learned)))
            similarity_source = f"matcher:{matcher.version}" + (
                "+image" if photo is not None else ""
            )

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

    image_corroborates = any(
        value is not None and value >= config.corroborating_similarity
        for value in (photo, embedding)
    )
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
            "similarity_source": similarity_source,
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
    "LearnedMatcher",
    "get_matcher",
    "load_matcher",
    "merge_rules",
    "set_matcher",
    "RELATED_CATEGORIES",
    "FusionCandidate",
    "FusionResult",
    "FusionThresholds",
    "MergeRule",
    "evaluate_fusion",
]
