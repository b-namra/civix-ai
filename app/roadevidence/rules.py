"""The rules that turn evidence about one road stretch into a status and a confidence.

This module is pure: no database, no clock of its own, no network. Give it the
evidence and the time and it returns an :class:`Assessment` with the reasons.

The rules, in order
-------------------
1. **An official update always wins.** If an official closure, restriction or
   slowdown applies to the stretch right now, the status comes from it alone.
   Nothing else (reports, photos, the risk table) can reopen or override it.
2. **Anonymous reports carry no weight.** A report from someone who is not
   signed in is stored but never counted: nobody can tell whether ten
   anonymous reports are ten people. Only signed-in citizens count, and each
   citizen counts once however many times they report.
3. **Several independent citizens beat one.** A road is LIKELY_BLOCKED only
   when at least two different signed-in citizens report it blocked and their
   combined weight is high enough. One citizen alone gives a CAUTION.
4. **One photo alone never closes a road.** Photo-model results are capped
   at ``photo_cap`` in total, below the caution threshold for blocking, and
   they cannot make a road LIKELY_BLOCKED without two independent citizens.
5. **Evidence decays.** Every item's weight halves every ``half_life`` minutes
   and is dropped after ``max_age``. An old report fades; it never stays forever.
6. **The risk table only raises suspicion.** A modelled flood risk for the
   stretch can add to CAUTION but can never block a road or beat a report.
7. **Reports that say "passable" count against blocked ones.**

All numbers in :class:`Params` are first guesses and are not calibrated against
real flood data. They are in one place so they can be tuned and tested.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from app.domain.enums import RoadCondition


class Status(StrEnum):
    CLOSED = "CLOSED"  # an official closure applies
    LIKELY_BLOCKED = "LIKELY_BLOCKED"  # several independent citizens say blocked
    CAUTION = "CAUTION"  # something is reported or an official slowdown applies
    OPEN = "OPEN"  # there is recent evidence and none of it says trouble
    UNKNOWN = "UNKNOWN"  # no usable evidence


class Source(StrEnum):
    OFFICIAL = "OFFICIAL"
    CITIZEN = "CITIZEN"
    ANONYMOUS = "ANONYMOUS"
    PHOTO_MODEL = "PHOTO_MODEL"
    RISK_TABLE = "RISK_TABLE"


@dataclass(frozen=True)
class Params:
    """UNCALIBRATED first guesses. Change them here and nowhere else."""

    citizen_weight: float = 0.35
    photo_weight: float = 0.25
    #: The most photo results can add up to, however many there are.
    photo_cap: float = 0.30
    #: The most a risk-table reading can add. Above the caution threshold, below blocking.
    risk_cap: float = 0.30
    #: "Difficult" or "shallow" is a weaker claim than "blocked".
    partial_factor: float = 0.6
    #: Each "passable" weight cuts the blocked score by up to this fraction.
    passable_damping: float = 0.8
    block_threshold: float = 0.50
    caution_threshold: float = 0.20
    min_independent_blockers: int = 2
    citizen_half_life: timedelta = timedelta(minutes=90)
    photo_half_life: timedelta = timedelta(minutes=90)
    risk_half_life: timedelta = timedelta(hours=24)
    #: Items older than this are ignored entirely.
    max_age: timedelta = timedelta(hours=6)
    risk_max_age: timedelta = timedelta(days=3)
    #: Weights below this are treated as faded away.
    min_weight: float = 0.03


DEFAULT_PARAMS = Params()

BLOCKING = frozenset({RoadCondition.IMPASSABLE, RoadCondition.DANGEROUS})
PARTIAL = frozenset({RoadCondition.SHALLOW, RoadCondition.DIFFICULT})


@dataclass(frozen=True)
class Report:
    """One citizen report or photo-model result about a stretch."""

    id: str
    source: Source  # CITIZEN, ANONYMOUS or PHOTO_MODEL
    condition: RoadCondition
    observed_at: datetime
    #: The signed-in citizen, or None. Independence is counted by this.
    reporter: str | None = None
    #: The photo model's own confidence (0-1). None for citizens.
    confidence: float | None = None


@dataclass(frozen=True)
class RiskReading:
    """One row of ``road_stretch_risk``."""

    road_stretch_id: str
    risk: float
    confidence: float
    assessed: datetime


@dataclass(frozen=True)
class OfficialFact:
    """An official update that applies to the stretch right now."""

    update_id: str | None
    blocked: bool
    kind: str
    cause: str | None = None


@dataclass(frozen=True)
class Reason:
    code: str
    text: str
    source: Source
    weight: float = 0.0
    ref: str | None = None
    age_minutes: float | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "text": self.text,
            "source": self.source.value,
            "weight": round(self.weight, 4),
            "ref": self.ref,
            "age_minutes": None if self.age_minutes is None else round(self.age_minutes, 1),
        }


@dataclass(frozen=True)
class Assessment:
    stretch_id: str
    status: Status
    confidence: float
    reasons: list[Reason]
    computed_at: datetime
    #: Counts used, for audit: independent citizens, anonymous ignored, photos...
    inputs: dict[str, Any] = field(default_factory=dict)

    def reasons_as_dicts(self) -> list[dict[str, Any]]:
        return [reason.as_dict() for reason in self.reasons]


def decay(age: timedelta, half_life: timedelta) -> float:
    """1.0 now, 0.5 after one half-life, and so on. Never negative."""
    return 0.5 ** (max(0.0, age.total_seconds()) / half_life.total_seconds())


def noisy_or(weights: list[float]) -> float:
    """Combine independent weights: each one adds, but the total never exceeds 1."""
    return 1.0 - math.prod(1.0 - w for w in weights)


def assess(
    stretch_id: str,
    now: datetime,
    *,
    official: list[OfficialFact] | None = None,
    reports: list[Report] | None = None,
    risk: RiskReading | None = None,
    params: Params = DEFAULT_PARAMS,
) -> Assessment:
    reports = reports or []
    official = official or []
    anonymous = [r for r in reports if r.source is Source.ANONYMOUS or r.reporter is None]
    anonymous = [r for r in anonymous if r.source is not Source.PHOTO_MODEL]

    # 1. An official update decides alone.
    if official:
        closing = [fact for fact in official if fact.blocked]
        chosen = closing[0] if closing else official[0]
        status = Status.CLOSED if closing else Status.CAUTION
        reasons = [
            Reason(
                "OFFICIAL_CLOSURE" if closing else "OFFICIAL_RESTRICTION",
                f"An official {chosen.kind.lower().replace('_', ' ')} applies"
                + (f" ({chosen.cause.lower().replace('_', ' ')})." if chosen.cause else "."),
                Source.OFFICIAL,
                1.0,
                chosen.update_id,
            )
        ]
        others = len(reports)
        if others:
            reasons.append(
                Reason(
                    "OFFICIAL_OVERRIDES",
                    f"{others} report(s) and photo result(s) were not counted because an "
                    "official update decides this stretch.",
                    Source.OFFICIAL,
                )
            )
        return Assessment(
            stretch_id, status, 1.0, reasons, now, {"official": len(official), "ignored": others}
        )

    reasons: list[Reason] = []
    if anonymous:
        reasons.append(
            Reason(
                "ANONYMOUS_IGNORED",
                f"{len(anonymous)} report(s) from people who were not signed in are recorded "
                "but not counted.",
                Source.ANONYMOUS,
            )
        )

    block: list[float] = []
    caution: list[float] = []
    passable: list[float] = []
    blockers: set[str] = set()

    # 2. One signed-in citizen counts once: their latest report.
    latest: dict[str, Report] = {}
    for report in reports:
        if report.source is not Source.CITIZEN or report.reporter is None:
            continue
        if (
            report.reporter not in latest
            or report.observed_at > latest[report.reporter].observed_at
        ):
            latest[report.reporter] = report
    for reporter, report in latest.items():
        age = now - report.observed_at
        if age > params.max_age:
            continue
        weight = params.citizen_weight * decay(age, params.citizen_half_life)
        if weight < params.min_weight:
            continue
        kind = _classify(report.condition)
        reasons.append(
            Reason(
                f"CITIZEN_{kind}",
                f"A signed-in citizen reported {report.condition.value.lower()}.",
                Source.CITIZEN,
                weight,
                report.id,
                age.total_seconds() / 60,
            )
        )
        if kind == "BLOCKED":
            block.append(weight)
            caution.append(weight)
            blockers.add(reporter)
        elif kind == "PARTIAL":
            caution.append(weight * params.partial_factor)
        else:
            passable.append(weight)

    # 4. Photo-model results: total capped, never enough alone.
    photo_block: list[float] = []
    photo_caution: list[float] = []
    for report in reports:
        if report.source is not Source.PHOTO_MODEL:
            continue
        age = now - report.observed_at
        if age > params.max_age:
            continue
        confidence = 0.5 if report.confidence is None else min(1.0, max(0.0, report.confidence))
        weight = params.photo_weight * confidence * decay(age, params.photo_half_life)
        if weight < params.min_weight:
            continue
        kind = _classify(report.condition)
        reasons.append(
            Reason(
                f"PHOTO_{kind}",
                f"A photo model rated the road {report.condition.value.lower()} "
                f"(model confidence {confidence:.2f}).",
                Source.PHOTO_MODEL,
                weight,
                report.id,
                age.total_seconds() / 60,
            )
        )
        if kind == "BLOCKED":
            photo_block.append(weight)
            photo_caution.append(weight)
        elif kind == "PARTIAL":
            photo_caution.append(weight * params.partial_factor)
        else:
            passable.append(weight)
    block.append(min(params.photo_cap, noisy_or(photo_block)))
    caution.append(min(params.photo_cap, noisy_or(photo_caution)))

    # 6. The risk table can only add suspicion.
    if risk is not None:
        age = now - risk.assessed
        if age <= params.risk_max_age:
            weight = (
                params.risk_cap
                * min(1.0, max(0.0, risk.risk))
                * min(1.0, max(0.0, risk.confidence))
                * decay(age, params.risk_half_life)
            )
            if weight >= params.min_weight:
                caution.append(weight)
                reasons.append(
                    Reason(
                        "RISK_TABLE",
                        f"The risk table rates this stretch {risk.risk:.2f} "
                        f"(confidence {risk.confidence:.2f}).",
                        Source.RISK_TABLE,
                        weight,
                        None,
                        age.total_seconds() / 60,
                    )
                )

    damp = 1.0 - params.passable_damping * noisy_or(passable)
    s_block = noisy_or(block) * damp
    s_caution = noisy_or(caution) * damp
    inputs = {
        "independent_blockers": len(blockers),
        "anonymous_ignored": len(anonymous),
        "citizens_counted": len(latest),
        "block_score": round(s_block, 4),
        "caution_score": round(s_caution, 4),
    }

    # 3. Several independent citizens beat one.
    if len(blockers) >= params.min_independent_blockers and s_block >= params.block_threshold:
        reasons.append(
            Reason(
                "INDEPENDENT_CITIZENS",
                f"{len(blockers)} different signed-in citizens report it blocked.",
                Source.CITIZEN,
            )
        )
        return Assessment(stretch_id, Status.LIKELY_BLOCKED, s_block, reasons, now, inputs)
    if s_block >= params.block_threshold and len(blockers) < params.min_independent_blockers:
        reasons.append(
            Reason(
                "NEEDS_MORE_CITIZENS",
                "Not enough independent citizens to call this road blocked "
                f"(needs {params.min_independent_blockers}).",
                Source.CITIZEN,
            )
        )
    if s_caution >= params.caution_threshold:
        return Assessment(stretch_id, Status.CAUTION, s_caution, reasons, now, inputs)
    if reasons and any(r.weight > 0 for r in reasons):
        return Assessment(stretch_id, Status.OPEN, 1.0 - s_caution, reasons, now, inputs)
    if not reasons:
        reasons.append(Reason("NO_EVIDENCE", "No usable recent evidence.", Source.RISK_TABLE))
    return Assessment(stretch_id, Status.UNKNOWN, 0.0, reasons, now, inputs)


def _classify(condition: RoadCondition) -> str:
    if condition in BLOCKING:
        return "BLOCKED"
    if condition in PARTIAL:
        return "PARTIAL"
    return "PASSABLE"
