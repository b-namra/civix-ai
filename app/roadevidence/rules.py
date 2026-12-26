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
   "Independent" is checked three ways: one account counts once, an account
   younger than ``new_account_age`` counts only ``new_account_factor`` of a
   normal one, and at most one report counts per network address (and per
   device) per stretch within ``source_window``. Five fresh accounts behind one
   address are one weak voice.
   LIKELY_BLOCKED never removes a road from the routing graph: it only slows it
   by a capped factor (see ``store.effect_for``). Only an official closure
   removes a road.
4. **One photo alone never closes a road.** Photo-model results are capped
   at ``photo_cap`` in total, below the caution threshold for blocking, and
   they cannot make a road LIKELY_BLOCKED without two independent citizens.
5. **Evidence decays.** Every item's weight halves every ``half_life`` minutes
   and is dropped after ``max_age``. An old report fades; it never stays forever.
6. **The risk table only raises suspicion, and only while it rains.** Its
   ``risk`` is a relative percentile index (how this stretch ranks against
   others), not a probability, and the model behind it ignores rain. So its
   confidence is capped at ``risk_confidence_cap``, a row with
   ``assessed=false`` carries no signal at all, and its weight is scaled by the
   rain accumulated over ``rain_short_window`` and ``rain_long_window``: with no
   rain it has no effect. It can add to CAUTION but never blocks a road.
7. **Reports that say "passable" count against blocked ones.**
8. **Staff can mark a road clear until an expiry.** A staff check (a
   :class:`Clearance`) sets aside every report from before the check and the risk
   table, so the road reads OPEN. Reports made after the check still count, so two
   new independent "blocked" reports make it LIKELY_BLOCKED again. An official
   closure or restriction still wins over a clearance.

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
    #: The most a risk-table reading can add, before its confidence (capped at
    #: ``risk_confidence_cap``) and the rain scale. 0.40 x 0.65 = 0.26: only a top-ranked
    #: stretch in heavy rain reaches the caution threshold alone; nothing reaches blocking.
    risk_cap: float = 0.40
    #: "Difficult" or "shallow" is a weaker claim than "blocked".
    partial_factor: float = 0.6
    #: Each "passable" weight cuts the blocked score by up to this fraction.
    passable_damping: float = 0.8
    block_threshold: float = 0.50
    caution_threshold: float = 0.20
    min_independent_blockers: int = 2
    #: Confidence of OPEN while a staff check (clearance) applies.
    cleared_confidence: float = 0.9
    #: Longest a staff check may last.
    clearance_max: timedelta = timedelta(hours=72)
    citizen_half_life: timedelta = timedelta(minutes=90)
    photo_half_life: timedelta = timedelta(minutes=90)
    risk_half_life: timedelta = timedelta(hours=24)
    #: Items older than this are ignored entirely.
    max_age: timedelta = timedelta(hours=6)
    risk_max_age: timedelta = timedelta(days=3)
    #: Weights below this are treated as faded away.
    min_weight: float = 0.03

    # --- independence (Sybil resistance) ---
    #: Accounts younger than this (at the time of the report) count for less.
    new_account_age: timedelta = timedelta(days=3)
    #: A young account's weight is multiplied by this.
    new_account_factor: float = 0.15
    #: At most one report counts per network address, and per device, per stretch
    #: within this window.
    source_window: timedelta = timedelta(hours=6)

    # --- what routing does with a reported (not official) verdict ---
    #: LIKELY_BLOCKED slows a stretch by this factor. It never removes it.
    likely_blocked_time_factor: float = 4.0
    #: CAUTION slows a stretch by this factor.
    caution_time_factor: float = 1.3
    #: No reported verdict can slow a stretch more than this.
    max_reported_time_factor: float = 4.0

    # --- the risk table ---
    #: The risk index is relative and ignores rain, so its confidence never exceeds this.
    risk_confidence_cap: float = 0.65
    rain_short_window: timedelta = timedelta(hours=3)
    rain_long_window: timedelta = timedelta(hours=24)
    #: REPORTING-RATE HEURISTIC, NOT A FLOOD PROBABILITY. Citizens' flood reports rise
    #: past about this much rain in the short window. The risk table's effect ramps
    #: up with rain and is full at this total.
    rain_report_rate_short_mm: float = 30.0
    #: The same heuristic over the long window: reports rise past about 50 mm in 24 h.
    rain_report_rate_long_mm: float = 50.0

    # --- linking a GPS report to a road ---
    #: A report is linked to the nearest road stretch only if it is at most this far away.
    report_snap_max_m: float = 40.0

    # --- merging citizen reports into one incident (app/application/fusion.py) ---
    #: Reports of the same category merge only if seen within this time of each other.
    merge_time_window: timedelta = timedelta(hours=48)
    #: Incidents further than this are not even compared.
    merge_search_radius_m: float = 250.0
    #: How close two reports of the same category must be to merge on their own,
    #: by kind of problem: one small object (a pothole), a larger object (a fallen
    #: tree, a dump), or an area (a flood). Further apart, a person decides.
    merge_distance_point_m: float = 5.0
    merge_distance_object_m: float = 15.0
    merge_distance_area_m: float = 40.0
    # --- alerts to subscribers (app/alerts) ---
    #: The same news (same road and status, or same rain window) to the same person is
    #: not repeated within this time, so a road flapping between statuses doesn't spam.
    alert_quiet_period: timedelta = timedelta(hours=2)
    #: At most this many alerts per person per hour are sent live or to the phone.
    #: The rest are still listed in the app, marked as held back.
    alert_user_hourly_limit: int = 6
    #: A saved area is a circle no larger than this.
    alert_area_max_radius_m: float = 3000.0
    #: At most this many active subscriptions per person.
    alert_max_subscriptions: int = 20
    #: A planned trip treats a road verdict (LIKELY_BLOCKED or CLOSED) older than this
    #: as faded: verdicts are only written when they change.
    trip_alert_verdict_max_age: timedelta = timedelta(hours=6)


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
    #: A keyed hash of the network address the report came from, or None.
    source_key: str | None = None
    #: A keyed hash of the device id the app sent, or None.
    device_key: str | None = None
    #: How old the reporter's account was when they reported. None if unknown.
    account_age: timedelta | None = None


@dataclass(frozen=True)
class RiskReading:
    """One row of ``road_stretch_risk``.

    ``risk`` is a relative percentile index between 0 and 1, not a probability.
    ``assessed`` says whether the model actually assessed the stretch; a row with
    ``assessed=False`` carries no signal. ``assessed_at`` is when it was produced.
    """

    road_stretch_id: str
    risk: float
    confidence: float
    assessed: bool
    assessed_at: datetime


@dataclass(frozen=True)
class RainTotals:
    """Rain that fell on a stretch, summed over the two windows in :class:`Params`."""

    short_mm: float
    long_mm: float
    #: False when the rain feed has failed or is stale: then the risk table has no effect.
    available: bool = True

    def as_dict(self, params: Params | None = None) -> dict[str, Any]:
        params = params or DEFAULT_PARAMS
        return {
            f"mm_last_{_hours(params.rain_short_window)}h": round(self.short_mm, 2),
            f"mm_last_{_hours(params.rain_long_window)}h": round(self.long_mm, 2),
            "risk_scale": round(rain_scale(self, params), 3),
            "risk_scale_kind": "reporting-rate heuristic, not a flood probability",
            "available": self.available,
        }


def _hours(window: timedelta) -> str:
    return f"{window.total_seconds() / 3600:g}"


#: Said wherever the rain scale is shown, so nobody reads it as a chance of flooding.
RAIN_HEURISTIC = (
    "reporting-rate heuristic, not a flood probability: citizens' flood reports rise "
    "past about 30 mm of rain in 3 h or 50 mm in 24 h"
)


def rain_scale(rain: RainTotals | None, params: Params) -> float:
    """0 with no rain, 1 at the reporting-rate thresholds; the wetter window decides.

    This is a reporting-rate heuristic (when people start reporting floods), not a
    flood probability.
    """
    if rain is None or not rain.available:
        return 0.0
    short = max(0.0, rain.short_mm) / params.rain_report_rate_short_mm
    long = max(0.0, rain.long_mm) / params.rain_report_rate_long_mm
    return min(1.0, max(short, long))


@dataclass(frozen=True)
class OfficialFact:
    """An official update that applies to the stretch right now."""

    update_id: str | None
    blocked: bool
    kind: str
    cause: str | None = None


@dataclass(frozen=True)
class Clearance:
    """Staff checked the stretch at ``checked_at`` and found it clear."""

    clearance_id: str
    checked_at: datetime
    expires_at: datetime
    reason: str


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
    return float(0.5 ** (max(0.0, age.total_seconds()) / half_life.total_seconds()))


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
    rain: RainTotals | None = None,
    params: Params = DEFAULT_PARAMS,
    cleared: Clearance | None = None,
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
        decided = [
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
            decided.append(
                Reason(
                    "OFFICIAL_OVERRIDES",
                    f"{others} report(s) and photo result(s) were not counted because an "
                    "official update decides this stretch.",
                    Source.OFFICIAL,
                )
            )
        return Assessment(
            stretch_id, status, 1.0, decided, now, {"official": len(official), "ignored": others}
        )

    # 8. A staff check sets aside what came before it.
    if cleared is not None and cleared.checked_at <= now < cleared.expires_at:
        return _cleared(stretch_id, now, cleared, reports, rain, params)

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

    # 3a. Independence: weigh each account, then keep one report per address and
    # per device. The heaviest report from an address is the one that counts.
    weighed: list[tuple[float, str, Report]] = []
    young = 0
    for reporter, report in latest.items():
        age = now - report.observed_at
        if age > params.max_age:
            continue
        weight = params.citizen_weight * decay(age, params.citizen_half_life)
        if report.account_age is not None and report.account_age < params.new_account_age:
            weight *= params.new_account_factor
            young += 1
        weighed.append((weight, reporter, report))
    weighed.sort(key=lambda item: (-item[0], item[2].observed_at, item[1]))
    seen_sources: set[str] = set()
    seen_devices: set[str] = set()
    same_source = 0
    counted: list[tuple[float, str, Report]] = []
    for weight, reporter, report in weighed:
        recent = now - report.observed_at <= params.source_window
        if recent and (
            (report.source_key is not None and report.source_key in seen_sources)
            or (report.device_key is not None and report.device_key in seen_devices)
        ):
            same_source += 1
            continue
        if recent and report.source_key is not None:
            seen_sources.add(report.source_key)
        if recent and report.device_key is not None:
            seen_devices.add(report.device_key)
        counted.append((weight, reporter, report))
    if young:
        reasons.append(
            Reason(
                "NEW_ACCOUNTS_DISCOUNTED",
                f"{young} report(s) came from accounts younger than "
                f"{_hours(params.new_account_age)} hours and count for less.",
                Source.CITIZEN,
            )
        )
    if same_source:
        reasons.append(
            Reason(
                "SAME_SOURCE_IGNORED",
                f"{same_source} report(s) came from a network address or device that "
                "already reported this stretch and were not counted again.",
                Source.CITIZEN,
            )
        )

    for weight, reporter, report in counted:
        age = now - report.observed_at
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

    # 6. The risk table can only add suspicion, and only while it rains.
    if risk is not None:
        age = now - risk.assessed_at
        scale = rain_scale(rain, params)
        if not risk.assessed:
            reasons.append(
                Reason(
                    "RISK_NOT_ASSESSED",
                    "The risk model did not assess this stretch, so the risk table says nothing.",
                    Source.RISK_TABLE,
                )
            )
        elif age <= params.risk_max_age:
            confidence = min(params.risk_confidence_cap, max(0.0, risk.confidence))
            weight = (
                params.risk_cap
                * min(1.0, max(0.0, risk.risk))
                * confidence
                * scale
                * decay(age, params.risk_half_life)
            )
            rank = f"{round(100 * min(1.0, max(0.0, risk.risk)))}th percentile"
            if rain is not None and not rain.available:
                reasons.append(
                    Reason(
                        "RAIN_FEED_DOWN",
                        "Live rain data is unavailable, so the risk table is not used.",
                        Source.RISK_TABLE,
                    )
                )
            elif scale <= 0.0:
                reasons.append(
                    Reason(
                        "RISK_NO_RAIN",
                        f"The risk table ranks this stretch at the {rank} (a relative index, "
                        "not a probability), but no rain has fallen, so it has no effect.",
                        Source.RISK_TABLE,
                        0.0,
                        None,
                        age.total_seconds() / 60,
                    )
                )
            elif weight >= params.min_weight:
                caution.append(weight)
                reasons.append(
                    Reason(
                        "RISK_TABLE",
                        f"The risk table ranks this stretch at the {rank} (a relative index, "
                        f"not a probability; confidence {confidence:.2f}), scaled to "
                        f"{scale:.0%} of its full effect by a rain reporting-rate heuristic "
                        "(not a flood probability).",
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
        "citizens_counted": len(counted),
        "new_accounts": young,
        "same_source_ignored": same_source,
        "rain_scale": round(rain_scale(rain, params), 3),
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


def _cleared(
    stretch_id: str,
    now: datetime,
    cleared: Clearance,
    reports: list[Report],
    rain: RainTotals | None,
    params: Params,
) -> Assessment:
    before = [r for r in reports if r.observed_at <= cleared.checked_at]
    after = [r for r in reports if r.observed_at > cleared.checked_at]
    inner = assess(stretch_id, now, reports=after, risk=None, rain=rain, params=params)
    check = Reason(
        "STAFF_CHECKED_CLEAR",
        f"Staff checked this road and marked it clear: {cleared.reason}",
        Source.OFFICIAL,
        1.0,
        cleared.clearance_id,
        (now - cleared.checked_at).total_seconds() / 60,
    )
    inputs = {
        **inner.inputs,
        "cleared": cleared.clearance_id,
        "cleared_until": cleared.expires_at.isoformat(),
        "cleared_ignored": len(before),
    }
    set_aside = (
        [
            Reason(
                "CLEARED_REPORTS_IGNORED",
                f"{len(before)} report(s) and photo result(s) from before the staff check "
                "were not counted.",
                Source.OFFICIAL,
            )
        ]
        if before
        else []
    )
    if inner.status in (Status.LIKELY_BLOCKED, Status.CAUTION):
        newer = Reason(
            "CLEAR_SUPERSEDED",
            "Newer reports came in after staff marked this road clear.",
            Source.OFFICIAL,
            0.0,
            cleared.clearance_id,
        )
        return Assessment(
            stretch_id,
            inner.status,
            inner.confidence,
            [*inner.reasons, check, newer, *set_aside],
            now,
            inputs,
        )
    kept = [r for r in inner.reasons if r.code != "NO_EVIDENCE"]
    return Assessment(
        stretch_id,
        Status.OPEN,
        max(params.cleared_confidence, inner.confidence if inner.status is Status.OPEN else 0.0),
        [check, *set_aside, *kept],
        now,
        inputs,
    )


def _classify(condition: RoadCondition) -> str:
    if condition in BLOCKING:
        return "BLOCKED"
    if condition in PARTIAL:
        return "PARTIAL"
    return "PASSABLE"
