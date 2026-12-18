"""Trust rules: from evidence about one road stretch to a status and a confidence.

Inputs
------
* official closures (from the official road update screen),
* reports from people (signed in or anonymous),
* photo-model results (already turned into a road condition),
* the passability risk table (``road_stretch_risk``).

Rules
-----
1. **An official closure always wins.** While it is active the stretch is
   ``CLOSED`` with confidence 1, whatever anyone else says.
2. **Several independent people beat one.** Each independent source has one
   vote (its newest word counts). To call a stretch ``IMPASSABLE`` without an
   official closure needs at least ``min_sources_to_block`` independent
   sources, at least one of them a signed-in person, and more weight saying
   "blocked" than saying "clear".
3. **One photo alone never closes a road.** A photo is one source, so on its
   own it can at most make the stretch ``CAUTION``. The same goes for one
   person, or for the risk table.
4. **Anonymous requests can never create official-level evidence.** Trust is
   set by the server from the login, never from the request. All anonymous
   reports together count as one source, with a low weight, so a single
   person can't pretend to be a crowd. Nothing but an official closure can
   ever produce ``CLOSED``.
5. **Evidence decays with age.** Each piece's weight halves every
   ``half_life`` and stops counting after ``max_age`` (both per kind).
6. **The output is a status plus a confidence, with the reasons.** Every
   verdict carries the reasons that led to it and the IDs of the evidence used,
   so it can be stored and explained.

Statuses: ``CLOSED`` (official), ``IMPASSABLE`` (corroborated reports),
``CAUTION`` (some trouble reported or likely), ``OPEN`` (reported clear) and
``UNKNOWN`` (nothing current).
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from app.domain.enums import RoadCondition
from app.evidence.risk_table import StretchRisk


class EvidenceKind(StrEnum):
    OFFICIAL_CLOSURE = "OFFICIAL_CLOSURE"
    CITIZEN_REPORT = "CITIZEN_REPORT"
    PHOTO_MODEL = "PHOTO_MODEL"


class Trust(StrEnum):
    OFFICIAL = "OFFICIAL"
    SIGNED_IN = "SIGNED_IN"
    ANONYMOUS = "ANONYMOUS"
    MODEL = "MODEL"


class RoadStatus(StrEnum):
    CLOSED = "CLOSED"
    IMPASSABLE = "IMPASSABLE"
    CAUTION = "CAUTION"
    OPEN = "OPEN"
    UNKNOWN = "UNKNOWN"


#: Every anonymous report shares this source key: together they are one source.
ANONYMOUS_SOURCE = "anonymous"
RISK_SOURCE = "risk-table"
#: Reason code on a verdict that is shown on the map but never changes routes.
MAP_ONLY = "MAP_ONLY"

BLOCKED = "blocked"
TROUBLE = "trouble"
CLEAR = "clear"

_BUCKET = {
    RoadCondition.IMPASSABLE: BLOCKED,
    RoadCondition.DANGEROUS: TROUBLE,
    RoadCondition.DIFFICULT: TROUBLE,
    RoadCondition.SHALLOW: TROUBLE,
    RoadCondition.PASSABLE: CLEAR,
}
_SEVERITY = {
    RoadCondition.PASSABLE: 0,
    RoadCondition.SHALLOW: 1,
    RoadCondition.DIFFICULT: 2,
    RoadCondition.DANGEROUS: 3,
    RoadCondition.IMPASSABLE: 4,
}


@dataclass(frozen=True)
class Evidence:
    id: str
    stretch_id: str
    kind: EvidenceKind
    trust: Trust
    condition: RoadCondition
    observed_at: datetime
    #: Who counts as one independent source (a user ID, ``anonymous``, a photo hash).
    source_key: str
    #: Used for photo results only; a person's report is never weighted by a
    #: number the client sends.
    confidence: float | None = None
    #: Official closures end at this time (``None``: until an official ends it).
    valid_until: datetime | None = None
    detail: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Reason:
    code: str
    message: str
    evidence_ids: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "evidence_ids": list(self.evidence_ids)}


@dataclass(frozen=True)
class Assessment:
    stretch_id: str
    status: RoadStatus
    confidence: float
    reasons: tuple[Reason, ...]
    evidence_ids: tuple[str, ...]
    assessed_at: datetime
    #: Worst condition among the evidence behind a CAUTION or IMPASSABLE verdict.
    condition: RoadCondition | None = None
    #: When this verdict stops being backed by its evidence (``None``: open-ended).
    valid_until: datetime | None = None

    @property
    def blocks_routes(self) -> bool:
        return self.status in {RoadStatus.CLOSED, RoadStatus.IMPASSABLE}

    def same_verdict(self, other: Assessment | None) -> bool:
        return (
            other is not None
            and other.status == self.status
            and round(other.confidence, 1) == round(self.confidence, 1)
            and other.evidence_ids == self.evidence_ids
        )


@dataclass(frozen=True)
class TrustRules:
    """Numbers behind the rules. Weights are in "one signed-in person" units."""

    weight: Mapping[Trust, float] = field(
        default_factory=lambda: {
            Trust.SIGNED_IN: 1.0,
            Trust.ANONYMOUS: 0.4,
            Trust.MODEL: 0.6,  # times the photo's own confidence
        }
    )
    risk_weight: float = 0.5  # times the table's confidence
    half_life: Mapping[EvidenceKind, timedelta] = field(
        default_factory=lambda: {
            EvidenceKind.CITIZEN_REPORT: timedelta(minutes=45),
            EvidenceKind.PHOTO_MODEL: timedelta(minutes=60),
        }
    )
    max_age: Mapping[EvidenceKind, timedelta] = field(
        default_factory=lambda: {
            EvidenceKind.CITIZEN_REPORT: timedelta(hours=4),
            EvidenceKind.PHOTO_MODEL: timedelta(hours=4),
        }
    )
    risk_half_life: timedelta = timedelta(hours=24)
    risk_max_age: timedelta = timedelta(hours=72)
    #: Risk at or above this suggests caution.
    risk_caution_at: float = 0.6
    min_sources_to_block: int = 2
    #: Total "blocked" weight needed to call a stretch impassable.
    min_block_weight: float = 1.5
    #: Total "trouble" weight needed for caution.
    min_caution_weight: float = 0.25
    #: How fast confidence grows with the amount of evidence.
    saturation_weight: float = 1.5
    #: Reports dated this far in the future (clock skew) are still accepted.
    clock_skew: timedelta = timedelta(minutes=2)

    def oldest_relevant(self, now: datetime) -> datetime:
        return now - max([*self.max_age.values(), self.risk_max_age])


DEFAULT_RULES = TrustRules()


@dataclass
class _Vote:
    source_key: str
    trust: Trust
    bucket: str
    weight: float
    condition: RoadCondition
    evidence_ids: list[str]
    kinds: set[EvidenceKind]
    expires_at: datetime


def _decay(age: timedelta, half_life: timedelta) -> float:
    return float(0.5 ** (max(age.total_seconds(), 0.0) / half_life.total_seconds()))


def _saturate(total: float, rules: TrustRules) -> float:
    return 1.0 - math.exp(-total / rules.saturation_weight)


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def assess(
    stretch_id: str,
    evidence: Iterable[Evidence],
    now: datetime,
    *,
    risk: StretchRisk | None = None,
    rules: TrustRules = DEFAULT_RULES,
) -> Assessment:
    """Apply the trust rules to everything known about one stretch at ``now``."""
    items = [item for item in evidence if item.stretch_id == stretch_id]

    # 1. An official closure always wins.
    officials = [
        item
        for item in items
        if item.kind is EvidenceKind.OFFICIAL_CLOSURE
        and item.trust is Trust.OFFICIAL
        and item.observed_at <= now
        and (item.valid_until is None or item.valid_until > now)
    ]
    if officials:
        official_ids = tuple(sorted(item.id for item in officials))
        others = len(items) - len(officials)
        closed = [Reason("OFFICIAL_CLOSURE", "Closed by the municipality.", official_ids)]
        if others:
            closed.append(
                Reason(
                    "OFFICIAL_OVERRIDES",
                    f"An official closure overrides {_plural(others, 'other report')}.",
                )
            )
        ends = [item.valid_until for item in officials]
        return Assessment(
            stretch_id,
            RoadStatus.CLOSED,
            1.0,
            tuple(closed),
            official_ids,
            now,
            RoadCondition.IMPASSABLE,
            None if any(end is None for end in ends) else max(e for e in ends if e is not None),
        )

    # 2. Everyone else: one vote per independent source, newest word counts.
    too_old: list[str] = []
    per_source: dict[str, list[Evidence]] = defaultdict(list)
    for item in items:
        if item.kind is EvidenceKind.OFFICIAL_CLOSURE or item.trust is Trust.OFFICIAL:
            continue  # an ended official closure; it says nothing now
        if item.observed_at > now + rules.clock_skew:
            continue
        if now - item.observed_at > rules.max_age[item.kind]:
            too_old.append(item.id)
            continue
        if item.kind is EvidenceKind.PHOTO_MODEL and item.confidence is None:
            continue
        per_source[item.source_key].append(item)

    votes: list[_Vote] = []
    for source_key, group in per_source.items():
        newest = max(group, key=lambda item: item.observed_at)
        bucket = _BUCKET[newest.condition]
        agreeing = [item for item in group if _BUCKET[item.condition] == bucket]
        best = 0.0
        for item in agreeing:
            base = rules.weight[item.trust]
            if item.kind is EvidenceKind.PHOTO_MODEL:
                base *= item.confidence or 0.0
            best = max(best, base * _decay(now - item.observed_at, rules.half_life[item.kind]))
        votes.append(
            _Vote(
                source_key=source_key,
                trust=Trust.SIGNED_IN
                if any(item.trust is Trust.SIGNED_IN for item in agreeing)
                else newest.trust,
                bucket=bucket,
                weight=best,
                condition=max((item.condition for item in agreeing), key=_SEVERITY.__getitem__),
                evidence_ids=sorted(item.id for item in agreeing),
                kinds={item.kind for item in agreeing},
                expires_at=max(item.observed_at + rules.max_age[item.kind] for item in agreeing),
            )
        )

    reasons: list[Reason] = []
    if risk is not None and risk.risk >= rules.risk_caution_at:
        age = now - risk.assessed
        if timedelta(0) <= age <= rules.risk_max_age:
            votes.append(
                _Vote(
                    source_key=RISK_SOURCE,
                    trust=Trust.MODEL,
                    bucket=TROUBLE,
                    weight=rules.risk_weight * risk.confidence * _decay(age, rules.risk_half_life),
                    condition=RoadCondition.DIFFICULT,
                    evidence_ids=[f"risk:{risk.road_stretch_id}"],
                    kinds=set(),
                    expires_at=risk.assessed + rules.risk_max_age,
                )
            )
            reasons.append(
                Reason(
                    "RISK_TABLE",
                    f"The passability risk table rates this stretch {risk.risk:.2f} "
                    f"(confidence {risk.confidence:.2f}).",
                    (f"risk:{risk.road_stretch_id}",),
                )
            )
        elif age > rules.risk_max_age:
            reasons.append(Reason("RISK_TABLE_TOO_OLD", "The risk table row is too old to count."))

    if too_old:
        reasons.append(
            Reason(
                "TOO_OLD",
                f"{_plural(len(too_old), 'report')} too old to count.",
                tuple(sorted(too_old)),
            )
        )
    if sum(1 for item in items if item.trust is Trust.ANONYMOUS) > 1:
        reasons.append(
            Reason("ANONYMOUS_COUNTED_ONCE", "Anonymous reports together count as one source.")
        )

    weight = {BLOCKED: 0.0, TROUBLE: 0.0, CLEAR: 0.0}
    for vote in votes:
        weight[vote.bucket] += vote.weight
    total = sum(weight.values())
    used = tuple(sorted({eid for vote in votes for eid in vote.evidence_ids}))
    if total <= 0:
        reasons.append(Reason("NO_EVIDENCE", "No current reports about this stretch."))
        return Assessment(stretch_id, RoadStatus.UNKNOWN, 0.0, tuple(reasons), (), now)

    def ids(*buckets: str) -> tuple[str, ...]:
        return tuple(sorted({e for v in votes if v.bucket in buckets for e in v.evidence_ids}))

    def worst(*buckets: str) -> RoadCondition:
        return max((v.condition for v in votes if v.bucket in buckets), key=_SEVERITY.__getitem__)

    def until(*buckets: str) -> datetime:
        return max(v.expires_at for v in votes if v.bucket in buckets)

    blockers = [v for v in votes if v.bucket == BLOCKED and v.source_key != RISK_SOURCE]
    signed_in_blockers = [v for v in blockers if v.trust is Trust.SIGNED_IN]
    saturation = _saturate(total, rules)

    if blockers:
        corroborated = (
            len(blockers) >= rules.min_sources_to_block
            and signed_in_blockers
            and weight[BLOCKED] > weight[CLEAR]
            and weight[BLOCKED] >= rules.min_block_weight
        )
        if corroborated:
            share = weight[BLOCKED] / (weight[BLOCKED] + weight[CLEAR] + 0.5 * weight[TROUBLE])
            reasons.insert(
                0,
                Reason(
                    "CORROBORATED_BLOCKED",
                    f"{_plural(len(blockers), 'independent source')} say the road is blocked.",
                    ids(BLOCKED),
                ),
            )
            if weight[CLEAR] > 0:
                reasons.append(
                    Reason(
                        "OUTVOTED",
                        "Fewer or older reports say it is clear.",
                        ids(CLEAR),
                    )
                )
            return Assessment(
                stretch_id,
                RoadStatus.IMPASSABLE,
                round(min(1.0, share * saturation), 4),
                tuple(reasons),
                used,
                now,
                RoadCondition.IMPASSABLE,
                until(BLOCKED),
            )
        # Why "blocked" wasn't enough.
        if len(blockers) < rules.min_sources_to_block:
            only = blockers[0]
            if only.kinds == {EvidenceKind.PHOTO_MODEL}:
                code, text = "PHOTO_ALONE", "One photo alone never closes a road."
            elif only.trust is Trust.ANONYMOUS:
                code, text = "ANONYMOUS_ALONE", "Anonymous reports alone never close a road."
            else:
                code, text = "SINGLE_SOURCE", "One source alone never closes a road."
            reasons.append(Reason(code, text, tuple(only.evidence_ids)))
        elif not signed_in_blockers:
            reasons.append(
                Reason(
                    "NEEDS_SIGNED_IN_REPORT",
                    "Closing a road needs at least one report from a signed-in person.",
                    ids(BLOCKED),
                )
            )
        elif weight[BLOCKED] <= weight[CLEAR]:
            reasons.append(
                Reason("DISPUTED", "As many recent reports say it is clear.", ids(CLEAR))
            )
        else:
            reasons.append(
                Reason(
                    "TOO_WEAK_TO_BLOCK", "The blocked reports are too old or weak.", ids(BLOCKED)
                )
            )

    trouble = weight[BLOCKED] + weight[TROUBLE]
    if trouble > weight[CLEAR] and trouble >= rules.min_caution_weight:
        reasons.insert(
            0,
            Reason(
                "TROUBLE_REPORTED",
                "Some evidence says this stretch is hard to pass.",
                ids(BLOCKED, TROUBLE),
            ),
        )
        if all(v.trust is Trust.ANONYMOUS for v in votes if v.bucket in {BLOCKED, TROUBLE}):
            reasons.append(Reason(MAP_ONLY, "Anonymous reports are shown but don't change routes."))
        return Assessment(
            stretch_id,
            RoadStatus.CAUTION,
            round(min(1.0, trouble / total * saturation), 4),
            tuple(reasons),
            used,
            now,
            worst(BLOCKED, TROUBLE),
            until(BLOCKED, TROUBLE),
        )
    if weight[CLEAR] > 0 and weight[CLEAR] >= trouble:
        reasons.insert(
            0,
            Reason(
                "REPORTED_CLEAR",
                f"{_plural(sum(1 for v in votes if v.bucket == CLEAR), 'source')} say it is clear.",
                ids(CLEAR),
            ),
        )
        return Assessment(
            stretch_id,
            RoadStatus.OPEN,
            round(min(1.0, weight[CLEAR] / total * saturation), 4),
            tuple(reasons),
            used,
            now,
            RoadCondition.PASSABLE,
            until(CLEAR),
        )
    reasons.insert(0, Reason("TOO_LITTLE", "Too little evidence to say anything."))
    return Assessment(stretch_id, RoadStatus.UNKNOWN, 0.0, tuple(reasons), used, now)


def assess_all(
    evidence: Iterable[Evidence],
    now: datetime,
    *,
    risks: Mapping[str, StretchRisk] | None = None,
    rules: TrustRules = DEFAULT_RULES,
    stretches: Iterable[str] = (),
) -> dict[str, Assessment]:
    """Assess every stretch that has evidence, a risk row or is named in ``stretches``."""
    by_stretch: dict[str, list[Evidence]] = defaultdict(list)
    for item in evidence:
        by_stretch[item.stretch_id].append(item)
    risks = risks or {}
    names = set(by_stretch) | set(stretches)
    names |= {sid for sid, row in risks.items() if row.risk >= rules.risk_caution_at}
    return {
        sid: assess(sid, by_stretch.get(sid, ()), now, risk=risks.get(sid), rules=rules)
        for sid in sorted(names)
    }
