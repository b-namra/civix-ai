"""Replay a list of timed events so a past flood can be shown.

A replay is a simulation. It runs the same rules as the live service
(``rules.py``) on a private, in-memory board with its own clock, so nothing it
does is written to the real evidence tables, changes a real road, or is seen by a
real traveller. Callers get back "what the system would have said, and when".

Events (each has ``at``, an ISO-8601 time with a zone):

* ``CLOSURE``  - an official update from ``at`` until ``until`` (or for good). Its
  ``official_kind`` says what the official source said: ``CLOSED`` (a closure order,
  the default), ``REPORTED_IMPASSABLE`` (officials said vehicles could not pass, e.g.
  a road under water: the stretch is blocked) or ``DISRUPTED`` (officials said traffic
  was disrupted: the stretch is slowed, by ``Params.caution_time_factor``, not blocked).
* ``REPORT``   - a citizen report; ``reporter`` names who (any label), ``null`` = anonymous.
* ``PHOTO``    - a photo-model result with its own ``confidence``.
* ``RAINFALL`` - rain at ``mm_per_hour`` over the listed ``stretch_ids`` from
  ``at`` until ``until``, or until the next RAINFALL event for that stretch.
  Rainfall is never turned into risk on its own. It is summed over the rain
  windows in ``rules.Params`` (3 h and 24 h) and only scales the risk table's
  rows for those stretches: with no rain, the risk table has no effect.

The risk rows come from the request (``risk_rows``) or, if it has none, from the
server's own risk table.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from app.domain.enums import RoadCondition, RoadUpdateDirection, RoutingMode, Vehicle
from app.roadevidence.rain import RainLedger
from app.roadevidence.risk_table import NoRiskSource, RiskSource
from app.roadevidence.rules import DEFAULT_PARAMS, RAIN_HEURISTIC, Params, RiskReading
from app.roadevidence.store import RoadEvidenceBoard, effect_for
from app.routing.conditions import ALL_VEHICLES, ConditionSource, RoadConditions, StretchEffect
from app.routing.network import RoadNetwork, RoutingError
from app.routing.types import RoutePoint

MAX_EVENTS = 500
MAX_FRAMES = 200
MAX_SPAN = timedelta(days=7)

NOTICE = (
    "Simulated replay. Nothing here is live evidence, and nothing was stored. "
    "Rainfall only scales the risk table, by a reporting-rate heuristic (not a flood "
    "probability) described in rain_model."
)


def rain_model(params: Params = DEFAULT_PARAMS) -> dict[str, Any]:
    """How this replay used rainfall and the risk table, returned with every replay."""
    short = params.rain_short_window.total_seconds() / 3600
    long = params.rain_long_window.total_seconds() / 3600
    return {
        "risk_meaning": (
            "risk is a relative percentile index (how a stretch ranks against others), "
            "not a probability, and the model behind it ignores rain"
        ),
        "risk_confidence_cap": params.risk_confidence_cap,
        "unassessed_rows": "a row with assessed=false carries no signal",
        "windows_hours": [short, long],
        "heuristic": RAIN_HEURISTIC,
        "reporting_rate_thresholds_mm": {
            f"{short:g}h": params.rain_report_rate_short_mm,
            f"{long:g}h": params.rain_report_rate_long_mm,
        },
        "scale": (
            f"scale = min(1, max(rain_{short:g}h / {params.rain_report_rate_short_mm:g} mm, "
            f"rain_{long:g}h / {params.rain_report_rate_long_mm:g} mm)); the risk table's "
            "weight is multiplied by this, so with no rain it has no effect. It says when "
            "people start reporting floods, not how likely a flood is"
        ),
        "rainfall_events": (
            "mm_per_hour holds from at until until, or until the next RAINFALL event for the "
            "same stretch; accumulation is rate times time inside each window"
        ),
        "calibrated": False,
    }


class ReplayError(ValueError):
    pass


@dataclass(frozen=True)
class Event:
    index: int
    at: datetime
    type: str
    stretch_ids: tuple[str, ...]
    condition: RoadCondition | None = None
    reporter: str | None = None
    confidence: float | None = None
    until: datetime | None = None
    cause: str | None = None
    mm_per_hour: float | None = None
    official_kind: str = "CLOSED"


#: What an official source can have said about a road, and how the replay applies it.
OFFICIAL_KINDS = {
    "CLOSED": ("CLOSED", True),
    "REPORTED_IMPASSABLE": ("REPORT_OF_AN_IMPASSABLE_ROAD", True),
    "DISRUPTED": ("REPORT_OF_DISRUPTED_TRAFFIC", False),
}


def parse_events(raw: list[dict[str, Any]]) -> list[Event]:
    if not raw:
        raise ReplayError("There are no events to replay.")
    if len(raw) > MAX_EVENTS:
        raise ReplayError(f"At most {MAX_EVENTS} events can be replayed at once.")
    events: list[Event] = []
    for index, item in enumerate(raw):
        kind = str(item.get("type", "")).upper()
        at = _time(item.get("at"), f"event {index}: at")
        if kind in {"CLOSURE", "REPORT", "PHOTO"}:
            stretch = item.get("stretch_id")
            if not isinstance(stretch, str) or not stretch:
                raise ReplayError(f"event {index}: {kind} needs a stretch_id")
            stretches = (stretch,)
        elif kind == "RAINFALL":
            listed = item.get("stretch_ids")
            if (
                not isinstance(listed, list)
                or not listed
                or not all(isinstance(s, str) for s in listed)
            ):
                raise ReplayError(f"event {index}: RAINFALL needs a list of stretch_ids")
            stretches = tuple(listed)
        else:
            raise ReplayError(f"event {index}: unknown type {item.get('type')!r}")
        condition = None
        if kind in {"REPORT", "PHOTO"}:
            try:
                condition = RoadCondition(str(item.get("condition", "")).upper())
            except ValueError as exc:
                raise ReplayError(
                    f"event {index}: unknown condition {item.get('condition')!r}"
                ) from exc
        until = _time(item["until"], f"event {index}: until") if item.get("until") else None
        if until is not None and until <= at:
            raise ReplayError(f"event {index}: until must be after at")
        mm = item.get("mm_per_hour")
        if kind == "RAINFALL" and not isinstance(mm, int | float):
            raise ReplayError(f"event {index}: RAINFALL needs mm_per_hour")
        official_kind = str(item.get("official_kind") or "CLOSED").upper()
        if kind == "CLOSURE" and official_kind not in OFFICIAL_KINDS:
            raise ReplayError(f"event {index}: unknown official_kind {item.get('official_kind')!r}")
        confidence = item.get("confidence")
        if confidence is not None and not (
            isinstance(confidence, int | float) and 0 <= confidence <= 1
        ):
            raise ReplayError(f"event {index}: confidence must be between 0 and 1")
        events.append(
            Event(
                index=index,
                at=at,
                type=kind,
                stretch_ids=stretches,
                condition=condition,
                reporter=str(item["reporter"]) if item.get("reporter") else None,
                confidence=None if confidence is None else float(confidence),
                until=until,
                cause=item.get("cause") if isinstance(item.get("cause"), str) else None,
                mm_per_hour=None if mm is None else max(0.0, float(mm)),
                official_kind=official_kind,
            )
        )
    events.sort(key=lambda e: (e.at, e.index))
    if events[-1].at - events[0].at > MAX_SPAN:
        raise ReplayError("A replay can cover at most 7 days.")
    return events


def _time(value: Any, label: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise ReplayError(f"{label} is not a time") from exc
    if parsed.tzinfo is None:
        raise ReplayError(f"{label} needs a time zone (e.g. ...Z or +05:45)")
    return parsed


class _RowsAsOf:
    """Risk rows given with the replay request; the newest row produced by the clock counts."""

    def __init__(self, rows: list[RiskReading], clock: list[datetime]) -> None:
        self.rows, self.clock = rows, clock

    async def latest(self, stretch_id: str) -> RiskReading | None:
        found = [
            r
            for r in self.rows
            if r.road_stretch_id == stretch_id and r.assessed_at <= self.clock[0]
        ]
        return max(found, key=lambda r: r.assessed_at) if found else None


class _RiskAsOf:
    """The risk source, as it stood at the replay's clock: rows produced later are hidden."""

    def __init__(self, source: RiskSource, clock: list[datetime]) -> None:
        self.source, self.clock = source, clock

    async def latest(self, stretch_id: str) -> RiskReading | None:
        reading = await self.source.latest(stretch_id)
        return None if reading is None or reading.assessed_at > self.clock[0] else reading


async def replay(
    events: list[Event],
    *,
    network: RoadNetwork | None = None,
    sample_minutes: int | None = None,
    trip: dict[str, Any] | None = None,
    risk: RiskSource | None = None,
    risk_rows: list[RiskReading] | None = None,
    params: Params = DEFAULT_PARAMS,
) -> dict[str, Any]:
    """Play the events in order and report the state after each (and at sample times)."""
    clock = [events[0].at]
    rain = RainLedger()
    closures = [e for e in events if e.type == "CLOSURE"]

    def official() -> list[StretchEffect]:
        return [_closure_effect(e, params) for e in closures if e.at <= clock[0]]

    board = RoadEvidenceBoard(
        risk=_RowsAsOf(risk_rows, clock)
        if risk_rows is not None
        else _RiskAsOf(risk or NoRiskSource(), clock),
        rain=rain,
        officials=official,
        clock=lambda: clock[0],
        params=params,
    )

    moments = sorted({e.at for e in events})
    if sample_minutes:
        step, t = timedelta(minutes=sample_minutes), events[0].at
        end = events[-1].at + timedelta(hours=6)  # long enough to see old evidence fade
        while t <= end and len(moments) < MAX_FRAMES:
            moments.append(t)
            t += step
        moments = sorted(set(moments))
    if len(moments) > MAX_FRAMES:
        raise ReplayError(f"That would make more than {MAX_FRAMES} frames; sample less often.")

    touched: list[str] = []
    for event in events:
        for stretch in event.stretch_ids:
            if stretch not in touched:
                touched.append(stretch)

    pending = list(events)
    frames: list[dict[str, Any]] = []
    previous: dict[str, str] = {}
    for moment in moments:
        applied: list[int] = []
        while pending and pending[0].at <= moment:
            event = pending.pop(0)
            clock[0] = event.at
            await _apply(board, rain, event)
            applied.append(event.index)
        clock[0] = moment
        states: dict[str, dict[str, Any]] = {}
        effects: list[StretchEffect] = list(official())
        for stretch in touched:
            result = await board.assess(stretch, store=False)
            states[stretch] = {
                "status": result.status.value,
                "confidence": round(result.confidence, 3),
                "reasons": [r.code for r in result.reasons],
            }
            totals = await rain.totals(stretch, moment, params)
            if totals is not None:
                states[stretch]["rain"] = totals.as_dict(params)
            effect = effect_for(result, moment, params)
            if effect is not None:
                effects.append(effect)
        frame: dict[str, Any] = {
            "at": moment.isoformat(),
            "events": applied,
            "stretches": states,
            "changed": [s for s, v in states.items() if previous.get(s) != v["status"]],
        }
        previous = {s: v["status"] for s, v in states.items()}
        if trip is not None and network is not None:
            frame["route"] = _route(network, effects, trip, moment)
        frames.append(frame)
    return {
        "simulated": True,
        "notice": NOTICE,
        "rain_model": rain_model(params),
        "frames": frames,
        "summary": {
            "events": len(events),
            "frames": len(frames),
            "stretches": touched,
            "first": events[0].at.isoformat(),
            "last": events[-1].at.isoformat(),
        },
    }


async def _apply(board: RoadEvidenceBoard, rain: RainLedger, event: Event) -> None:
    stretch = event.stretch_ids[0]
    if event.type == "REPORT":
        assert event.condition is not None
        await board.submit_citizen(stretch, event.condition, reporter=event.reporter)
    elif event.type == "PHOTO":
        assert event.condition is not None
        await board.submit_photo_result(
            stretch,
            event.condition,
            0.5 if event.confidence is None else event.confidence,
            observed_at=event.at,
        )
    elif event.type == "RAINFALL":
        for stretch in event.stretch_ids:
            rain.set_rate(stretch, event.at, event.mm_per_hour or 0.0, event.until)
    # CLOSURE is read from the list of closures: it needs no stored evidence.


def _closure_effect(event: Event, params: Params = DEFAULT_PARAMS) -> StretchEffect:
    kind, blocks = OFFICIAL_KINDS.get(event.official_kind, OFFICIAL_KINDS["CLOSED"])
    return StretchEffect(
        stretch_id=event.stretch_ids[0],
        direction=RoadUpdateDirection.BOTH,
        starts_at=event.at,
        ends_at=event.until,
        blocked=ALL_VEHICLES if blocks else frozenset(),
        source=ConditionSource.OFFICIAL,
        time_factor=1.0 if blocks else params.caution_time_factor,
        kind=kind,
        cause=event.cause,
        update_id=f"replay-{event.index}",
    )


def _route(
    network: RoadNetwork,
    effects: list[StretchEffect],
    trip: dict[str, Any],
    moment: datetime,
) -> dict[str, Any]:
    conditions = RoadConditions(network, effects, version=f"replay-{moment.isoformat()}")
    try:
        route = network.route(
            RoutePoint(float(trip["origin"]["lat"]), float(trip["origin"]["lon"])),
            RoutePoint(float(trip["destination"]["lat"]), float(trip["destination"]["lon"])),
            vehicle=Vehicle(trip.get("vehicle", "CAR")),
            mode=RoutingMode(trip.get("mode", "FASTEST")),
            conditions=conditions,
            depart_at=moment,
            suggest_wait=False,
        )
    except RoutingError as exc:
        return {"found": False, "code": exc.code}
    stretches: list[str] = []
    for edge in route.edges:
        if not stretches or stretches[-1] != edge.physical_segment_id:
            stretches.append(edge.physical_segment_id)
    return {
        "found": True,
        "duration_seconds": round(route.duration_seconds, 1),
        "distance_m": round(route.distance_m, 1),
        "stretches": stretches,
    }


def known_stretches(network: RoadNetwork) -> Callable[[str], bool]:
    return network.segment_exists
