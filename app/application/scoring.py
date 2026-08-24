"""Explicit, auditable baseline severity/impact/priority scoring."""

from __future__ import annotations

from dataclasses import dataclass


def _clamp(value: float) -> float:
    return round(max(0.0, min(1.0, value)), 4)


@dataclass(frozen=True)
class ImpactFeatures:
    severity: float
    exposure: float
    location_criticality: float
    road_network_disruption: float
    persistence: float
    recurrence: float


@dataclass(frozen=True)
class PriorityFeatures:
    impact: float
    confidence: float
    urgency: float
    municipal_policy_boost: float = 0.0


@dataclass(frozen=True)
class ScoreResult:
    score: float
    version: str
    components: dict[str, float]
    method: str = "explicit_rule_baseline"


class RuleBasedScorer:
    """Baseline A. Coefficients are policy choices, never described as learned."""

    version = "civix-rule-score-v1"
    impact_weights = {
        "severity": 0.30,
        "exposure": 0.20,
        "location_criticality": 0.18,
        "road_network_disruption": 0.17,
        "persistence": 0.08,
        "recurrence": 0.07,
    }
    priority_weights = {"impact": 0.55, "confidence": 0.15, "urgency": 0.30}

    def impact(self, features: ImpactFeatures) -> ScoreResult:
        values = {name: _clamp(float(getattr(features, name))) for name in self.impact_weights}
        score = sum(values[name] * weight for name, weight in self.impact_weights.items())
        return ScoreResult(_clamp(score), self.version, values)

    def priority(self, features: PriorityFeatures) -> ScoreResult:
        values = {
            "impact": _clamp(features.impact),
            "confidence": _clamp(features.confidence),
            "urgency": _clamp(features.urgency),
            "municipal_policy_boost": max(-0.25, min(0.25, features.municipal_policy_boost)),
        }
        base = sum(values[name] * weight for name, weight in self.priority_weights.items())
        return ScoreResult(_clamp(base + values["municipal_policy_boost"]), self.version, values)


class RankingModel:
    """Baseline B interface for a future validated ML ranker."""

    version: str

    def predict_priority(self, features: PriorityFeatures) -> ScoreResult:
        raise NotImplementedError


def civic_pressure(
    *,
    severity: float,
    impact: float,
    confidence: float,
    recency: float,
    verification: float,
    road_disruption: float,
) -> ScoreResult:
    components = {
        "severity": _clamp(severity),
        "impact": _clamp(impact),
        "confidence": _clamp(confidence),
        "recency": _clamp(recency),
        "verification": _clamp(verification),
        "road_disruption": _clamp(road_disruption),
    }
    weights = {
        "severity": 0.22,
        "impact": 0.25,
        "confidence": 0.14,
        "recency": 0.13,
        "verification": 0.10,
        "road_disruption": 0.16,
    }
    return ScoreResult(
        _clamp(sum(components[key] * weights[key] for key in weights)),
        "civic-pressure-v1",
        components,
    )


__all__ = [
    "ImpactFeatures",
    "PriorityFeatures",
    "RankingModel",
    "RuleBasedScorer",
    "ScoreResult",
    "civic_pressure",
]
