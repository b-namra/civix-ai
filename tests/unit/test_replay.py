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
#: The risk table for the replay: MIDDLE ranks high, as a relative index.
RISK_ROWS = [
    {
        "road_stretch_id": MIDDLE,
        "risk": 0.9,
        "confidence": 0.9,
        "assessed": True,
        "assessed_at": "2026-07-10T00:00:00Z",
    }
]


async def _play(body: dict) -> dict:  # type: ignore[type-arg]
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(URL, json=body)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.asyncio
async def test_a_flood_plays_out_in_order_with_reasons(monkeypatch: pytest.MonkeyPatch) -> None:
    _live_service(monkeypatch, MAIN_NODES, MAIN_WAYS)
    # Order in the request is irrelevant.
    result = await _play({"events": list(reversed(FLOOD)), "risk_rows": RISK_ROWS})
    assert result["simulated"] is True
    status = [f["stretches"][MIDDLE]["status"] for f in result["frames"]]
    # When the rain starts nothing has accumulated, so the risk table says nothing; one
    # citizen is a caution; two make it likely blocked; the official closure rules.
    assert status == ["UNKNOWN", "CAUTION", "LIKELY_BLOCKED", "CLOSED"]
    # "events" are positions in the request, which was sent in reverse order.
    assert [f["events"] for f in result["frames"]] == [[3], [2], [1], [0]]
    assert result["frames"][2]["changed"] == [MIDDLE]
    assert "INDEPENDENT_CITIZENS" in result["frames"][2]["stretches"][MIDDLE]["reasons"]
    assert result["frames"][0]["stretches"][MIDDLE]["reasons"] == ["RISK_NO_RAIN"]
    assert "RISK_TABLE" in result["frames"][1]["stretches"][MIDDLE]["reasons"]


@pytest.mark.asyncio
async def test_sampling_shows_the_closure_ending_and_evidence_fading(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _live_service(monkeypatch, MAIN_NODES, MAIN_WAYS)
    result = await _play({"events": FLOOD, "sample_minutes": 60, "risk_rows": RISK_ROWS})
    by_time = {f["at"][11:16]: f["stretches"][MIDDLE]["status"] for f in result["frames"]}
    assert by_time["08:00"] == "CLOSED"  # still inside the closure
    assert by_time["09:00"] != "CLOSED"  # the closure has ended
    # Hours later the citizens' reports have faded; only the rain-scaled risk is left.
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


@pytest.mark.asyncio
async def test_rain_is_accumulated_over_windows_and_only_scales_the_risk_table(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _live_service(monkeypatch, MAIN_NODES, MAIN_WAYS)
    rain = [
        {
            "at": "2026-07-10T06:00:00Z",
            "type": "RAINFALL",
            "stretch_ids": [MIDDLE],
            "mm_per_hour": 20,
            "until": "2026-07-10T07:30:00Z",
        }
    ]
    result = await _play({"events": rain, "sample_minutes": 30, "risk_rows": RISK_ROWS})
    doc = result["rain_model"]
    assert doc["windows_hours"] == [3.0, 24.0]
    assert doc["risk_confidence_cap"] == 0.65 and doc["calibrated"] is False
    assert "not a probability" in doc["risk_meaning"]
    frames = {f["at"][11:16]: f["stretches"][MIDDLE] for f in result["frames"]}
    # 20 mm/h for 30 minutes is 10 mm; it stopped at 07:30 after 30 mm in total.
    assert frames["06:30"]["rain"]["mm_last_3h"] == 10.0
    assert frames["08:00"]["rain"]["mm_last_3h"] == 30.0
    assert frames["11:00"]["rain"]["mm_last_3h"] == 0.0  # it all fell more than 3 h ago
    assert frames["11:00"]["rain"]["mm_last_24h"] == 30.0
    assert frames["06:00"]["rain"]["risk_scale"] == 0.0

    # Rain with no risk rows changes nothing: rainfall is never turned into risk by itself.
    alone = await _play({"events": rain, "sample_minutes": 30, "risk_rows": []})
    assert {f["stretches"][MIDDLE]["status"] for f in alone["frames"]} == {"UNKNOWN"}

    # A row the model did not assess carries no signal, however hard it rains.
    unassessed = [{**RISK_ROWS[0], "assessed": False, "risk": "", "confidence": ""}]
    quiet = await _play({"events": rain, "sample_minutes": 30, "risk_rows": unassessed})
    after = {f["at"][11:16]: f["stretches"][MIDDLE] for f in quiet["frames"]}
    assert after["08:00"]["status"] == "UNKNOWN"
    assert after["08:00"]["reasons"] == ["RISK_NOT_ASSESSED"]
