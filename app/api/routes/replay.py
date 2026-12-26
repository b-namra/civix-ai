"""Replay a past flood: closures, reports, photo results and rainfall, played in time order.

Public and read-only in effect: the replay runs on a private simulated board and
stores nothing (see ``app/roadevidence/replay.py``).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app import replay_scenarios
from app.roadevidence.replay import MAX_EVENTS, ReplayError, parse_events, replay
from app.roadevidence.risk_table import RiskTableError, parse_rows
from app.routing.network import RoutingError
from app.routing.service import get_routing_service

router = APIRouter(tags=["replay"])


class ReplayRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    events: list[dict[str, Any]] = Field(min_length=1, max_length=MAX_EVENTS)
    #: Also show the state every N minutes between events, to watch evidence fade.
    sample_minutes: int | None = Field(default=None, ge=1, le=180)
    #: Optional trip, planned at every frame: {"origin": {lat, lon}, "destination": {...}}.
    trip: dict[str, Any] | None = None
    #: Optional road_stretch_risk rows to replay with (road_stretch_id, risk, confidence,
    #: assessed, assessed_at). Without them the server's own risk table is used.
    risk_rows: list[dict[str, Any]] | None = Field(default=None, max_length=5000)


@router.post("/replay")
async def replay_events(payload: ReplayRequest) -> dict[str, Any]:
    try:
        events = parse_events(payload.events)
    except ReplayError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    risk_rows = None
    if payload.risk_rows is not None:
        try:
            risk_rows = parse_rows(payload.risk_rows, loaded_at=events[0].at)
        except RiskTableError as exc:
            raise HTTPException(status_code=422, detail=f"Bad risk_rows: {exc}") from exc
    service = get_routing_service()
    network = None
    try:
        network = await service.network()
    except RoutingError:
        if payload.trip is not None:
            raise HTTPException(
                status_code=503, detail="A trip replay needs an imported road network."
            ) from None
    if network is not None:
        unknown = sorted(
            {s for e in events for s in e.stretch_ids if not network.segment_exists(s)}
        )
        if unknown:
            raise HTTPException(status_code=422, detail=f"Unknown road stretch: {unknown[0]}")
    if payload.trip is not None and not {"origin", "destination"} <= set(payload.trip):
        raise HTTPException(status_code=422, detail="trip needs origin and destination")
    try:
        return await replay(
            events,
            network=network,
            sample_minutes=payload.sample_minutes,
            trip=payload.trip,
            risk=service.evidence_board.risk,
            risk_rows=risk_rows,
            params=service.evidence_board.params,
        )
    except ReplayError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=f"Bad trip: {exc}") from exc


# ---------------------------------------------------------------------- scenarios


class ScenarioRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sample_minutes: int | None = Field(default=None, ge=1, le=180)
    #: Replay without the scenario's trip.
    without_trip: bool = False


@router.get("/replay/scenarios")
async def list_scenarios() -> list[dict[str, Any]]:
    """Ready-made scenarios (see ``docs/demo-replay.md``)."""
    return replay_scenarios.available()


@router.post("/replay/scenarios/{name}")
async def play_scenario(name: str, payload: ScenarioRequest | None = None) -> dict[str, Any]:
    """Play a scenario on this server's map. Simulated: nothing is stored or changed."""
    payload = payload or ScenarioRequest()
    try:
        scenario = replay_scenarios.load(name)
    except replay_scenarios.ScenarioError as exc:
        raise HTTPException(status_code=404, detail="Unknown scenario") from exc
    service = get_routing_service()
    try:
        network = await service.network()
    except RoutingError as exc:
        raise HTTPException(
            status_code=503, detail="A scenario replay needs an imported road network."
        ) from exc
    try:
        resolved = replay_scenarios.resolve(scenario, network)
    except replay_scenarios.ScenarioError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not resolved.events:
        raise HTTPException(
            status_code=422,
            detail="None of the scenario's places is on this map. See map_note.",
        )
    trip = None if payload.without_trip else scenario.get("trip")
    try:
        result = await replay(
            parse_events(resolved.events),
            network=network,
            sample_minutes=payload.sample_minutes or scenario.get("sample_minutes"),
            trip=trip,
            risk=service.evidence_board.risk,
            params=service.evidence_board.params,
        )
    except ReplayError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    result["scenario"] = {
        "name": scenario["name"],
        "title": scenario["title"],
        "description": scenario["description"],
        "map_note": scenario.get("map_note"),
        "sources": scenario.get("sources", []),
        "synthetic_notice": scenario.get("synthetic_reports", {}).get("notice"),
        "placed": resolved.placed,
        "off_map": resolved.off_map,
        "counts": resolved.counts,
        "trip_check": replay_scenarios.trip_check(scenario, network, resolved)
        if trip is not None
        else None,
        "unplaced": scenario.get("unplaced", []),
        "rain": resolved.rain,
        "trip": trip,
    }
    return result
