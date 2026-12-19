"""Replay a past flood: closures, reports, photo results and rainfall, played in time order.

Public and read-only in effect: the replay runs on a private simulated board and
stores nothing (see ``app/roadevidence/replay.py``).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.roadevidence.replay import MAX_EVENTS, ReplayError, parse_events, replay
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


@router.post("/replay")
async def replay_events(payload: ReplayRequest) -> dict[str, Any]:
    try:
        events = parse_events(payload.events)
    except ReplayError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    network = None
    try:
        network = await get_routing_service().network()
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
            events, network=network, sample_minutes=payload.sample_minutes, trip=payload.trip
        )
    except ReplayError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=f"Bad trip: {exc}") from exc
