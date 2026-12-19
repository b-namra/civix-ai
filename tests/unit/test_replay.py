"""Replaying a past flood: timed events in, what the system would have said out."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.main import app
from app.roadevidence.replay import ReplayError, parse_events
from app.routing.osm_network import stretch_id
from tests.unit.test_road_network import MAIN_NODES, MAIN_WAYS
from tests.unit.test_routing_api import _live_service, _stretches

MIDDLE = stretch_id([2, 3])
URL = "/api/v1/replay"
TRIP = {
    "origin": {"lat": 27.7, "lon": 85.3005},
    "destination": {"lat": 27.7, "lon": 85.3055},
    "vehicle": "CAR",
    "mode": "FASTEST",
}


def event(at: str, kind: str, **extra: object) -> dict[str, object]:
    return {"at": f"2026-07-10T{at}:00Z", "type": kind, "stretch_id": MIDDLE, **extra}


FLOOD = [
    {"at": "2026-07-10T06:00:00Z", "type": "RAINFALL", "stretch_ids": [MIDDLE], "mm_per_hour": 55},
    event("06:30", "REPORT", condition="IMPASSABLE", reporter="asha"),
    event("06:40", "REPORT", condition="IMPASSABLE", reporter="binod"),
    event("07:00", "CLOSURE", until="2026-07-10T09:00:00Z"),
]


async def _play(body: dict) -> dict:  # type: ignore[type-arg]
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(URL, json=body)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.asyncio
async def test_a_flood_plays_out_in_order_with_reasons(monkeypatch: pytest.MonkeyPatch) -> None:
    _live_service(monkeypatch, MAIN_NODES, MAIN_WAYS)
    result = await _play({"events": list(reversed(FLOOD))})  # order in the request is irrelevant
    assert result["simulated"] is True
    status = [f["stretches"][MIDDLE]["status"] for f in result["frames"]]
    # Rain alone is not trouble; one citizen is a caution; two close it; the official closure rules.
    assert status == ["OPEN", "CAUTION", "LIKELY_BLOCKED", "CLOSED"]
    # "events" are positions in the request, which was sent in reverse order.
    assert [f["events"] for f in result["frames"]] == [[3], [2], [1], [0]]
    assert result["frames"][2]["changed"] == [MIDDLE]
    assert "INDEPENDENT_CITIZENS" in result["frames"][2]["stretches"][MIDDLE]["reasons"]
    assert result["frames"][0]["stretches"][MIDDLE]["reasons"] == ["RISK_TABLE"]


@pytest.mark.asyncio
async def test_sampling_shows_the_closure_ending_and_evidence_fading(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _live_service(monkeypatch, MAIN_NODES, MAIN_WAYS)
    result = await _play({"events": FLOOD, "sample_minutes": 60})
    by_time = {f["at"][11:16]: f["stretches"][MIDDLE]["status"] for f in result["frames"]}
    assert by_time["08:00"] == "CLOSED"  # still inside the closure
    assert by_time["09:00"] != "CLOSED"  # the closure has ended
    # Hours later the citizens' reports have faded; only the old rain reading is left.
    assert by_time["13:00"] == "OPEN"
    assert result["frames"][-1]["stretches"][MIDDLE]["reasons"] == ["RISK_TABLE"]


@pytest.mark.asyncio
async def test_a_trip_is_replanned_at_every_frame(monkeypatch: pytest.MonkeyPatch) -> None:
    _live_service(monkeypatch, MAIN_NODES, MAIN_WAYS)
    result = await _play({"events": FLOOD, "trip": TRIP})
    uses_middle = [MIDDLE in f["route"]["stretches"] for f in result["frames"]]
    # Open at first, then routed around once citizens (and later an official) close it.
    assert uses_middle[0] is True
    assert uses_middle[2:] == [False, False]
    assert all(f["route"]["found"] for f in result["frames"])


@pytest.mark.asyncio
async def test_replay_never_touches_the_live_service(monkeypatch: pytest.MonkeyPatch) -> None:
    service = _live_service(monkeypatch, MAIN_NODES, MAIN_WAYS)
    await _play({"events": FLOOD})
    assert service.evidence_board.effects() == []
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        plan = (await client.post("/api/v1/routes/plan", json=TRIP)).json()
    assert MIDDLE in _stretches(plan)


@pytest.mark.asyncio
async def test_bad_replays_are_refused_clearly(monkeypatch: pytest.MonkeyPatch) -> None:
    _live_service(monkeypatch, MAIN_NODES, MAIN_WAYS)
    cases = [
        {"events": [event("06:00", "WIZARD")]},
        {
            "events": [
                {
                    "at": "2026-07-10T06:00:00",
                    "type": "REPORT",
                    "stretch_id": MIDDLE,
                    "condition": "IMPASSABLE",
                }
            ]
        },  # no time zone
        {"events": [event("06:00", "REPORT", condition="SOGGY")]},
        {
            "events": [
                {
                    "at": "2026-07-10T06:00:00Z",
                    "type": "REPORT",
                    "stretch_id": "nowhere",
                    "condition": "IMPASSABLE",
                }
            ]
        },
        {"events": [event("06:00", "CLOSURE", until="2026-07-10T05:00:00Z")]},
        {"events": [event("06:00", "REPORT", condition="IMPASSABLE")], "trip": {"origin": {}}},
    ]
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for body in cases:
            assert (await client.post(URL, json=body)).status_code == 422, body
        assert (await client.post(URL, json={"events": []})).status_code == 422


def test_limits_on_size_and_span() -> None:
    many = [event("06:00", "REPORT", condition="IMPASSABLE")] * 501
    with pytest.raises(ReplayError):
        parse_events(many)
    wide = [
        {"at": "2026-07-01T00:00:00Z", "type": "CLOSURE", "stretch_id": "a"},
        {"at": "2026-07-20T00:00:00Z", "type": "CLOSURE", "stretch_id": "a"},
    ]
    with pytest.raises(ReplayError, match="7 days"):
        parse_events(wide)
