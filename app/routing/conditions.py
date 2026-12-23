"""One interface for road conditions: *this stretch, at this time, for this vehicle*.

Every source of road information becomes a list of :class:`StretchEffect`
objects: "from time A to time B, in this direction of this stretch, these
vehicles can't pass and the rest go this much slower". Today the sources are

* official road updates (closures, vehicle restrictions, one-way changes and
  slowdowns entered by municipal staff), and
* verified road evidence that says a road is impassable.

Citizen reports and the AI road model can plug in later by producing the same
effects with their own :class:`ConditionSource`.

Who wins
--------
Each source has a priority. At a given moment, only the effects from the
highest-priority source that has anything to say about that direction of that
stretch count. Officials have the highest priority, so an official update
always beats a report or a model; an AI model can never re-open a road that an
official closed, and can't close one that an official marked as slow.

:class:`RoadConditions` compiles the effects once for a loaded network. The
router asks :meth:`RoadConditions.edge_condition` for every road it considers,
at the time the traveller would get there; the live trip checker asks the same
question for the roads still ahead. That shared question is why planning and
rerouting can't disagree.
"""

from __future__ import annotations

import bisect
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import TYPE_CHECKING

from app.domain.enums import RoadUpdateDirection, Vehicle
from app.routing.evidence import is_hard_closure
from app.routing.types import EvidenceRecord

if TYPE_CHECKING:
    from app.routing.network import RoadNetwork

ALL_VEHICLES = frozenset(Vehicle)
FOREVER = float("inf")


class ConditionSource(StrEnum):
    OFFICIAL = "OFFICIAL"
    VERIFIED_REPORT = "VERIFIED_REPORT"
    CITIZEN_REPORT = "CITIZEN_REPORT"  # not produced yet
    AI_MODEL = "AI_MODEL"  # not produced yet


PRIORITY: dict[ConditionSource, int] = {
    ConditionSource.OFFICIAL: 100,
    ConditionSource.VERIFIED_REPORT: 50,
    ConditionSource.CITIZEN_REPORT: 20,
    ConditionSource.AI_MODEL: 10,
}


@dataclass(frozen=True)
class StretchEffect:
    """What one source says about one stretch for a period of time."""

    stretch_id: str
    direction: RoadUpdateDirection
    starts_at: datetime
    ends_at: datetime | None  # None: until someone ends it
    blocked: frozenset[Vehicle]  # vehicles that can't pass
    source: ConditionSource
    time_factor: float = 1.0  # >= 1; travel time multiplier for vehicles that can pass
    kind: str = "CLOSED"
    cause: str | None = None
    update_id: str | None = None
    road_name: str | None = None
    updated_at: datetime | None = None
    #: A full closure also blocks other mapped roads drawn on top of this one.
    blocks_overlaps: bool = False
    #: Only this part of the stretch (metres from its first point), not all of it.
    span: tuple[float, float] | None = None


@dataclass(frozen=True)
class StretchCondition:
    passable: bool
    time_factor: float = 1.0
    #: The effect that decided this (blocking one first, else the slowest one).
    effect: StretchEffect | None = None
    #: True when blocked only because this road is drawn on top of a closed one.
    via_overlap: bool = False

    @property
    def normal(self) -> bool:
        return self.passable and self.time_factor == 1.0


OPEN = StretchCondition(passable=True)


@dataclass(frozen=True)
class _Rule:
    start: float
    end: float
    priority: int
    blocked: frozenset[Vehicle]
    factor: float
    effect: StretchEffect
    via_overlap: bool
    span: tuple[float, float] | None = None


def _touches(span: tuple[float, float] | None, within: tuple[float, float] | None) -> bool:
    """Does a traveller covering ``within`` (metres along the stretch) meet the rule's span?

    A rule for the whole stretch (no span) always applies. Passing along the stretch
    (positive length) meets a span only if they share some road; touching at one point
    does not. A single position (a start or destination) meets it if it lies on the span.
    """
    if span is None or within is None:
        return True
    low, high = within
    if high - low < 1e-6:
        return span[0] - 1e-6 <= low <= span[1] + 1e-6
    return low < span[1] - 1e-6 and high > span[0] + 1e-6


def _ts(value: datetime | None, default: float) -> float:
    return default if value is None else value.timestamp()


@dataclass
class RoadConditions:
    """Effects compiled onto a network's directed edges."""

    network: RoadNetwork
    effects: Sequence[StretchEffect] = ()
    version: str = "0"
    _rules: dict[int, list[_Rule]] = field(default_factory=dict, init=False, repr=False)
    _changes: list[float] = field(default_factory=list, init=False, repr=False)

    def __post_init__(self) -> None:
        rules: dict[int, list[_Rule]] = defaultdict(list)
        changes: set[float] = set()
        for effect in self.effects:
            index = self.network.stretch_index.get(effect.stretch_id)
            if index is None:
                continue  # stretch not in this map (e.g. an older import)
            start, end = _ts(effect.starts_at, -FOREVER), _ts(effect.ends_at, FOREVER)
            if end <= start:
                continue
            changes.update(t for t in (start, end) if abs(t) != FOREVER)
            priority = PRIORITY[effect.source]
            stretch = self.network.stretches[index]
            edges = {
                RoadUpdateDirection.FORWARD: [stretch.forward],
                RoadUpdateDirection.BACKWARD: [stretch.backward],
                RoadUpdateDirection.BOTH: [stretch.forward, stretch.backward],
            }[effect.direction]
            for edge in edges:
                if edge >= 0:
                    rules[edge].append(
                        _Rule(
                            start,
                            end,
                            priority,
                            effect.blocked,
                            effect.time_factor,
                            effect,
                            False,
                            effect.span,
                        )
                    )
            if (
                effect.blocks_overlaps
                and effect.span is None
                and effect.direction == RoadUpdateDirection.BOTH
                and effect.blocked == ALL_VEHICLES
            ):
                for other in self.network.overlapping_cached(index):
                    item = self.network.stretches[other]
                    for edge in (item.forward, item.backward):
                        if edge >= 0:
                            rules[edge].append(
                                _Rule(start, end, priority, ALL_VEHICLES, 1.0, effect, True)
                            )
        self._rules = dict(rules)
        self._changes = sorted(changes)

    # ------------------------------------------------------------------ questions

    def has_rules(self, edge: int) -> bool:
        return edge in self._rules

    def edge_condition(
        self,
        edge: int,
        at: float,
        vehicle: Vehicle,
        within: tuple[float, float] | None = None,
    ) -> StretchCondition:
        """Condition of one directed edge at ``at`` (Unix seconds) for ``vehicle``.

        ``within`` is the part of the stretch the traveller covers (metres from its first
        point, low to high); a closure of only a part of the stretch counts only if it
        meets that part. Without it, the whole stretch is meant.
        """
        rules = self._rules.get(edge)
        if not rules:
            return OPEN
        active = [
            rule for rule in rules if rule.start <= at < rule.end and _touches(rule.span, within)
        ]
        if not active:
            return OPEN
        top = max(rule.priority for rule in active)
        winners = [rule for rule in active if rule.priority == top]
        for rule in winners:
            if vehicle in rule.blocked:
                return StretchCondition(False, 1.0, rule.effect, rule.via_overlap)
        slowest = max(winners, key=lambda rule: rule.factor)
        if slowest.factor <= 1.0:
            return OPEN
        return StretchCondition(True, slowest.factor, slowest.effect, False)

    def condition_at(
        self, stretch_id: str, forward: bool, at: datetime, vehicle: Vehicle
    ) -> StretchCondition:
        """Condition of a stretch, in one travel direction, at a time, for a vehicle.

        ``forward`` means travelling from the stretch's first point to its last.
        """
        index = self.network.stretch_index.get(stretch_id)
        if index is None:
            return OPEN
        stretch = self.network.stretches[index]
        edge = stretch.forward if forward else stretch.backward
        if edge < 0:
            return StretchCondition(passable=False)  # the map has no such direction
        return self.edge_condition(edge, at.timestamp(), vehicle)

    def blocking_ends_after(self, at: float, effects: Iterable[StretchEffect]) -> list[float]:
        """Times after ``at`` when any of these effects stop, soonest first."""
        ends = {
            _ts(effect.ends_at, FOREVER) for effect in effects if _ts(effect.ends_at, FOREVER) > at
        }
        return sorted(t for t in ends if t != FOREVER)

    def next_change_after(self, at: float) -> float | None:
        index = bisect.bisect_right(self._changes, at)
        return self._changes[index] if index < len(self._changes) else None


# ---------------------------------------------------------------------- sources


def effects_from_evidence(
    evidence: Sequence[EvidenceRecord], now: datetime | None = None
) -> list[StretchEffect]:
    """Verified, unexpired IMPASSABLE evidence closes its stretch until it expires."""
    now = now or datetime.now(tz=UTC)
    return [
        StretchEffect(
            stretch_id=record.physical_segment_id,
            direction=RoadUpdateDirection.BOTH,
            starts_at=record.observed_at,
            ends_at=record.expires_at,
            blocked=ALL_VEHICLES,
            source=ConditionSource.VERIFIED_REPORT,
            kind="CLOSED",
            cause=None,
            update_id=record.id,
            updated_at=record.observed_at,
            blocks_overlaps=True,
        )
        for record in evidence
        if is_hard_closure(record, now)
    ]
