"""Replay: play a list of timed events through the trust rules to show a past flood.

Nothing here touches live data. Events live only in memory for the length of
the request, nothing is stored, routes aren't changed and open trips aren't
warned. Every response says ``mode: REPLAY``.

Events
------
``CLOSURE`` / ``CLOSURE_END``
    An official closure that happened (it ends at ``until`` or at a later
    ``CLOSURE_END``). In the replay it wins, exactly as it would live.
``REPORT``
    A person's report, signed in or anonymous. ``source`` says which events
    came from the same person (anonymous ones all count as one source).
``PHOTO``
    A photo-model result, already as a condition plus a confidence.
``RAINFALL``
    Rain in millimetres per hour, for the listed stretches or (none listed)
    the whole valley.

How rain counts
---------------
Rain itself never changes a status. While it rains at least
``rain_min_mm_per_hour``, each stretch's row in the passability risk table
counts as fresh evidence, with its confidence scaled by
``mm_per_hour / rain_full_mm_per_hour`` (capped at 1). When the rain stops the
risk evidence ages like any other. Like every model input it can make a
stretch ``CAUTION`` but never closes it.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any

from app.domain.enums import RoadCondition
from app.evidence.risk_table import StretchRisk
from app.evidence.trust import (
    ANONYMOUS_SOURCE,
    DEFAULT_RULES,
    Assessment,
    Evidence,
    EvidenceKind,
    RoadStatus,
    Trust,
    TrustRules,
    assess_all,
)

MAX_FRAMES = 2_000
NOTICE = (
    "Replay of past events. Nothing here is live: no road was closed, no route "
    "changed and nothing was stored."
)


class ReplayError(ValueError):
    pass


@dataclass(frozen=True)
class RainRules:
    rain_min_mm_per_hour: float = 2.0
    rain_full_mm_per_hour: float = 20.0


@dataclass(frozen=True)
class Event:
    at: datetime
    type: str
    stretch_ids: tuple[str, ...] = ()
    condition: RoadCondition | None = None
    reporter: str = "ANONYMOUS"
    source: str | None = None
    confidence: float | None = None
    mm_per_hour: float | None = None
    until: datetime | None = None
    label: str | None = None

    def describe(self) -> str:
        if self.label:
            return self.label
        where = ", ".join(self.stretch_ids[:3]) + ("…" if len(self.stretch_ids) > 3 else "")
        if self.type == "RAINFALL":
            return f"Rain {self.mm_per_hour:g} mm/h" + (f" on {where}" if where else "")
        if self.type in {"REPORT", "PHOTO"} and self.condition is not None:
            return f"{self.type.title()}: {self.condition.value.lower()} on {where}"
        return f"{self.type.replace('_', ' ').title()} on {where}"


@dataclass
class Change:
    stretch_id: str
    now: Assessment
    previous_status: RoadStatus


@dataclass
class Frame:
    at: datetime
    events: list[str]
    rainfall_mm_per_hour: float | None
    counts: dict[str, int]
    changes: list[Change] = field(default_factory=list)


@dataclass
class _Rain:
    mm_per_hour: float
    since: datetime


def _times(
    events: Sequence[Event], step: timedelta | None, until: datetime | None
) -> list[datetime]:
    moments = {event.at for event in events}
    start, end = min(moments), max(moments)
    if until is not None:
        if until < start:
            raise ReplayError("until is before the first event")
        end = max(end, until)
        moments.add(end)
    if step is not None and step.total_seconds() > 0:
        if (end - start) / step > MAX_FRAMES:
            raise ReplayError(f"that step would make more than {MAX_FRAMES} frames")
        moment = start
        while moment < end:
            moments.add(moment)
            moment += step
    if len(moments) > MAX_FRAMES:
        raise ReplayError(f"more than {MAX_FRAMES} distinct times")
    return sorted(moments)


def _rain_risks(
    risks: Mapping[str, StretchRisk],
    rain: Mapping[str, _Rain],
    valley: _Rain | None,
    last_rain: Mapping[str, datetime],
    rules: RainRules,
) -> dict[str, StretchRisk]:
    """Risk rows as rain makes them count right now (see the module notes)."""
    result: dict[str, StretchRisk] = {}
    for sid, row in risks.items():
        current = rain.get(sid) or valley
        if current is not None and current.mm_per_hour >= rules.rain_min_mm_per_hour:
            scale = min(1.0, current.mm_per_hour / rules.rain_full_mm_per_hour)
            result[sid] = replace(row, confidence=row.confidence * scale, assessed=current.since)
        elif sid in last_rain:
            # Rain stopped: the risk evidence keeps its last strength and ages from then.
            result[sid] = replace(row, assessed=last_rain[sid])
    return result


def replay(
    events: Sequence[Event],
    *,
    risks: Mapping[str, StretchRisk] | None = None,
    step: timedelta | None = None,
    until: datetime | None = None,
    rules: TrustRules = DEFAULT_RULES,
    rain_rules: RainRules = RainRules(),  # noqa: B008
) -> list[Frame]:
    """One frame per event time (and per ``step``), with what changed in each."""
    if not events:
        raise ReplayError("no events")
    ordered = sorted(events, key=lambda event: event.at)
    risks = dict(risks or {})
    evidence: list[Evidence] = []
    closures: dict[str, Evidence] = {}
    rain: dict[str, _Rain] = {}
    valley: _Rain | None = None
    strength: dict[str, float] = {}  # risk confidence while it last rained, per stretch
    last_rain: dict[str, datetime] = {}
    statuses: dict[str, RoadStatus] = {}
    touched: set[str] = set()
    frames: list[Frame] = []
    index = 0
    for moment in _times(ordered, step, until):
        happened: list[str] = []
        while index < len(ordered) and ordered[index].at <= moment:
            event = ordered[index]
            index += 1
            happened.append(event.describe())
            touched.update(event.stretch_ids)
            if event.type == "CLOSURE":
                for sid in event.stretch_ids:
                    closures[sid] = Evidence(
                        id=f"replay-closure:{uuid.uuid4()}",
                        stretch_id=sid,
                        kind=EvidenceKind.OFFICIAL_CLOSURE,
                        trust=Trust.OFFICIAL,
                        condition=RoadCondition.IMPASSABLE,
                        observed_at=event.at,
                        source_key="replay-official",
                        valid_until=event.until,
                    )
            elif event.type == "CLOSURE_END":
                for sid in event.stretch_ids:
                    if sid in closures:
                        closures[sid] = replace(closures[sid], valid_until=event.at)
            elif event.type in {"REPORT", "PHOTO"}:
                assert event.condition is not None
                photo = event.type == "PHOTO"
                signed_in = event.reporter == "SIGNED_IN" and not photo
                source = (
                    f"replay:{event.source}"
                    if event.source and (signed_in or photo)
                    else ANONYMOUS_SOURCE
                    if not signed_in
                    else f"replay:{uuid.uuid4()}"
                )
                for sid in event.stretch_ids:
                    evidence.append(
                        Evidence(
                            id=f"replay:{uuid.uuid4()}",
                            stretch_id=sid,
                            kind=EvidenceKind.PHOTO_MODEL if photo else EvidenceKind.CITIZEN_REPORT,
                            trust=Trust.MODEL
                            if photo
                            else Trust.SIGNED_IN
                            if signed_in
                            else Trust.ANONYMOUS,
                            condition=event.condition,
                            observed_at=event.at,
                            source_key=source,
                            confidence=event.confidence if photo else None,
                        )
                    )
            elif event.type == "RAINFALL":
                assert event.mm_per_hour is not None
                state = _Rain(event.mm_per_hour, event.at)
                targets = event.stretch_ids or tuple(risks)
                if event.stretch_ids:
                    for sid in event.stretch_ids:
                        rain[sid] = state
                else:
                    valley = state
                    rain = {}
                if event.mm_per_hour < rain_rules.rain_min_mm_per_hour:
                    for sid in targets:
                        if sid in strength:
                            last_rain[sid] = event.at
        # Remember how strongly risk counted while it rained, for when it stops.
        live_rows = _rain_risks(risks, rain, valley, {}, rain_rules)
        for sid, row in live_rows.items():
            strength[sid] = row.confidence
            last_rain.pop(sid, None)
        stopped = {
            sid: replace(risks[sid], confidence=strength[sid], assessed=when)
            for sid, when in last_rain.items()
        }
        current_risks = {**stopped, **live_rows}

        verdicts = assess_all(
            [*evidence, *closures.values()],
            moment,
            risks=current_risks,
            rules=rules,
            stretches=touched | set(statuses),
        )
        changes: list[Change] = []
        for sid, verdict in verdicts.items():
            before = statuses.get(sid, RoadStatus.UNKNOWN)
            if verdict.status is not before:
                changes.append(Change(sid, verdict, before))
            statuses[sid] = verdict.status
        counts: dict[str, int] = {}
        for status in statuses.values():
            if status is not RoadStatus.UNKNOWN:
                counts[status.value] = counts.get(status.value, 0) + 1
        mm = valley.mm_per_hour if valley else None
        if mm is None and rain:
            mm = max(item.mm_per_hour for item in rain.values())
        if happened or changes:
            frames.append(Frame(moment, happened, mm, counts, changes))
    return frames


def to_events(items: Sequence[Any]) -> list[Event]:
    """From :class:`app.application.evidence_schemas.ReplayEvent` objects."""
    return [
        Event(
            at=item.at,
            type=item.type,
            stretch_ids=tuple(item.stretch_ids),
            condition=item.condition,
            reporter=item.reporter,
            source=item.source,
            confidence=item.confidence,
            mm_per_hour=item.mm_per_hour,
            until=item.until,
            label=item.label,
        )
        for item in items
    ]
