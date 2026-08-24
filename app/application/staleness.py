"""Explicit confidence decay and re-verification decisions for stale incidents."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime


@dataclass(frozen=True)
class StalenessPolicy:
    half_life_hours: float = 48.0
    reverification_after_hours: float = 72.0
    hide_prominence_below_confidence: float = 0.25
    version: str = "staleness-v1"


@dataclass(frozen=True)
class StalenessResult:
    confidence: float
    request_reverification: bool
    prominent: bool
    age_hours: float
    policy_version: str


def evaluate_staleness(
    last_seen_at: datetime,
    current_confidence: float,
    *,
    now: datetime | None = None,
    policy: StalenessPolicy | None = None,
) -> StalenessResult:
    config = policy or StalenessPolicy()
    reference = now or datetime.now(UTC)
    age_hours = max(0.0, (reference - last_seen_at).total_seconds() / 3600)
    decayed = max(0.0, min(1.0, current_confidence)) * math.pow(
        0.5, age_hours / config.half_life_hours
    )
    return StalenessResult(
        confidence=round(decayed, 4),
        request_reverification=age_hours >= config.reverification_after_hours,
        prominent=decayed >= config.hide_prominence_below_confidence,
        age_hours=round(age_hours, 2),
        policy_version=config.version,
    )


__all__ = ["StalenessPolicy", "StalenessResult", "evaluate_staleness"]
