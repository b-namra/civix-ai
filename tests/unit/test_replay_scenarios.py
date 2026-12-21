"""Replay scenarios: the flood scenario's own rules, and playing a scenario on a map."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app import replay_scenarios
from app.api.main import app
from app.infrastructure.config import settings
from app.roadevidence.replay import OFFICIAL_KINDS
from app.routing.osm_network import stretch_id
from tests.unit.test_road_network import LAT, MAIN_NODES, MAIN_WAYS
from tests.unit.test_routing_api import TRIP, _live_service

FLOOD = "kathmandu_flood_2024_09_28"
AB, BC, CD = stretch_id([1, 2]), stretch_id([2, 3]), stretch_id([3, 4])


def test_the_flood_scenario_cites_officials_and_marks_every_report_synthetic() -> None:
    scenario = replay_scenarios.load(FLOOD)
    start = datetime.fromisoformat(scenario["starts_at"])
    end = datetime.fromisoformat(scenario["ends_at"])
    assert (start.day, end.day) == (27, 29)
    sources = {s["id"]: s for s in scenario["sources"]}
    assert all(s["url"].startswith("https://") and s["published"] for s in sources.values())
    for item in scenario["official_reports"]:
        assert item["sources"] and all(i in sources for i in item["sources"])
        assert item["official_source"] and item["official_kind"] in OFFICIAL_KINDS
        assert start <= datetime.fromisoformat(item["at"]) <= end
        assert '"' not in item["summary"] and "“" not in item["summary"]  # no quoted text
        if item.get("placement") == "inferred":
            assert item["placement_note"]
    for item in scenario["press_reports"]:
        assert item["sources"] and all(i in sources for i in item["sources"])
        assert "names no official" in item["summary"]
    synthetic = scenario["synthetic_reports"]
    assert synthetic["notice"].startswith("SYNTHETIC")
    for report in synthetic["reports"]:
        assert report["reporter"].startswith("synthetic-")
        assert start <= datetime.fromisoformat(report["at"]) <= end
    raw = json.dumps(scenario)
    assert "mm_per_hour" not in raw and "hourly" not in raw and '"quote"' not in raw
    assert "Open-Meteo" in scenario["rain"]["provider"]


def test_how_many_official_items_fall_inside_the_default_map_area() -> None:
    scenario = replay_scenarios.load(FLOOD)
    bounds = replay_scenarios.default_bounds()
    inside = [
        o for o in scenario["official_reports"] if replay_scenarios._inside(o["point"], bounds)
    ]
    assert {o["id"] for o in inside} == {
        "bishnumati-corridor",
        "bagmati-corridor",
        "kirtipur",
        "swayambhu",
        "balaju",
    }
    assert not [o for o in inside if o["official_kind"] == "CLOSED"]  # no closure orders


def _scenario(**extra: Any) -> dict[str, Any]:
    return {
        "name": "test_flood",
        "title": "Test flood",
        "description": "A test.",
        "starts_at": "2024-09-28T06:00:00+05:45",
        "ends_at": "2024-09-28T12:00:00+05:45",
        "sample_minutes": 60,
        "snap_max_m": 60,
        "sources": [{"id": "s1", "url": "https://example.org/a", "published": "2024-09-28"}],
        "rain": {"provider": "Open-Meteo historical weather API (archive)", "points": []},
        "official_reports": [
            {
                "id": "main-road",
                "at": "2024-09-28T08:00:00+05:45",
                "official_kind": "REPORTED_IMPASSABLE",
                "place": "Main Road",
                "point": {"lat": LAT, "lon": 85.303},
                "official_source": "Police",
                "sources": ["s1"],
                "summary": "Police said the road was under water.",
            },
            {
                "id": "north-lane",
                "at": "2024-09-28T09:00:00+05:45",
                "official_kind": "DISRUPTED",
                "place": "North Lane",
                "point": {"lat": LAT + 0.002, "lon": 85.303},
                "official_source": "Police",
                "sources": ["s1"],
                "summary": "Police said traffic was disrupted.",
            },
            {
                "id": "far-away",
                "at": "2024-09-28T08:00:00+05:45",
                "official_kind": "CLOSED",
                "place": "Off the map",
                "point": {"lat": LAT + 0.1, "lon": 85.5},
                "official_source": "Police",
                "sources": ["s1"],
                "summary": "Closed.",
            },
        ],
        "press_reports": [
            {
                "id": "paper",
                "at": "2024-09-28T06:30:00+05:45",
                "condition": "IMPASSABLE",
                "place": "West end",
                "point": {"lat": LAT, "lon": 85.301},
                "sources": ["s1"],
                "summary": "A paper says it was blocked; it names no official.",
            }
        ],
        "synthetic_reports": {
            "notice": "SYNTHETIC test reports.",
            "reports": [
                {
                    "at": f"2024-09-28T07:{m}:00+05:45",
                    "place": "East end",
                    "point": {"lat": LAT, "lon": 85.305},
                    "condition": "IMPASSABLE",
                    "reporter": f"synthetic-citizen-{n}",
                }
                for n, m in ((1, "00"), (2, "10"))
            ],
        },
        "trip": TRIP,
        **extra,
    }


@pytest.fixture
def scenario_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(replay_scenarios, "SCENARIO_DIR", tmp_path / "scenarios")
    monkeypatch.setattr(settings, "replay_rain_dir", str(tmp_path / "rain"))
    (tmp_path / "scenarios").mkdir()
    return tmp_path


async def _post(path: str) -> Any:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.post(path, json={})


@pytest.mark.asyncio
async def test_a_scenario_plays_on_the_map_with_rain_and_the_trip_reroutes(
    scenario_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _live_service(monkeypatch, MAIN_NODES, MAIN_WAYS)
    (scenario_dir / "scenarios/test_flood.json").write_text(json.dumps(_scenario()))
    (scenario_dir / "rain").mkdir()
    hourly = [{"at": f"2024-09-28T{h:02d}:00:00+05:45", "mm": 12.5} for h in range(0, 12)]
    (scenario_dir / "rain/test_flood.json").write_text(
        json.dumps({"provider": "Open-Meteo", "attribution": "Open-Meteo.com", "hourly": hourly})
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        listed = (await client.get("/api/v1/replay/scenarios")).json()
        assert [(s["name"], s["rain_loaded"]) for s in listed] == [("test_flood", True)]
        response = await client.post("/api/v1/replay/scenarios/test_flood", json={})
    assert response.status_code == 200, response.text
    body = response.json()
    meta = body["scenario"]
    assert body["simulated"] is True
    assert [p["stretch_id"] for p in meta["placed"] if p.get("id") == "main-road"] == [BC]
    assert [o["id"] for o in meta["off_map"]] == ["far-away"]
    assert meta["synthetic_notice"].startswith("SYNTHETIC")
    assert meta["rain"]["loaded"] is True and meta["rain"]["hours"] == 12

    assert meta["counts"]["official_reports"] == 3
    assert meta["trip_check"]["crosses_affected_road"] is True
    assert BC in meta["trip_check"]["affected_stretches_on_route"]

    frames = body["frames"]
    before = next(f for f in frames if f["at"].startswith("2024-09-28T07:10"))
    after = next(f for f in frames if f["at"].startswith("2024-09-28T08:00"))
    later = next(f for f in frames if f["at"].startswith("2024-09-28T09:00"))
    assert before["stretches"][BC]["status"] != "CLOSED"
    assert after["stretches"][BC]["status"] == "CLOSED"  # officials said it was under water
    assert "OFFICIAL_CLOSURE" in after["stretches"][BC]["reasons"]
    assert before["stretches"][CD]["status"] == "LIKELY_BLOCKED"  # two synthetic reports
    # One press report is one unofficial voice: it can't make a road likely blocked.
    assert before["stretches"][AB]["status"] != "LIKELY_BLOCKED"
    # "Disrupted" slows a road (an official restriction) but doesn't close it.
    north = next(p["stretch_id"] for p in meta["placed"] if p.get("id") == "north-lane")
    assert later["stretches"][north]["status"] == "CAUTION"
    assert BC in before["route"]["stretches"] and BC not in after["route"]["stretches"]
    assert after["stretches"][BC]["rain"]["mm_last_3h"] == 37.5  # 3 h of 12.5 mm/h


@pytest.mark.asyncio
async def test_without_rain_it_says_how_to_fetch_it_and_bad_scenarios_are_refused(
    scenario_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _live_service(monkeypatch, MAIN_NODES, MAIN_WAYS)
    (scenario_dir / "scenarios/test_flood.json").write_text(json.dumps(_scenario()))
    response = await _post("/api/v1/replay/scenarios/test_flood")
    rain = response.json()["scenario"]["rain"]
    assert rain["loaded"] is False and "fetch_replay_rain.py" in rain["how"]

    assert (await _post("/api/v1/replay/scenarios/nope")).status_code == 404
    assert (await _post("/api/v1/replay/scenarios/..%2Fsecrets")).status_code == 404

    bad = _scenario()
    bad["synthetic_reports"]["reports"][0]["reporter"] = "asha"
    (scenario_dir / "scenarios/test_flood.json").write_text(json.dumps(bad))
    assert (await _post("/api/v1/replay/scenarios/test_flood")).status_code == 422


def test_a_report_about_a_road_covers_that_road_near_the_point_only() -> None:
    from tests.unit.test_road_network import _network

    network = _network(MAIN_NODES, MAIN_WAYS)
    scenario = _scenario()
    item = scenario["official_reports"][0]
    item["along"] = {"roads": ["main road"], "within_m": 5000}
    resolved = replay_scenarios.resolve(scenario, network)
    placed = next(p for p in resolved.placed if p.get("id") == "main-road")
    assert set(placed["stretch_ids"]) == {AB, BC, CD}  # every Main Road stretch, no North Lane
    closures = [e for e in resolved.events if e["type"] == "CLOSURE"]
    assert {e["stretch_id"] for e in closures} >= {AB, BC, CD}

    item["along"] = {"roads": ["main road"], "within_m": 1}
    resolved = replay_scenarios.resolve(scenario, network)
    placed = next(p for p in resolved.placed if p.get("id") == "main-road")
    assert placed["stretch_ids"] == [BC]  # nothing within 1 m: falls back to the snapped stretch

    item["along"] = {"roads": [], "within_m": 100}
    with pytest.raises(replay_scenarios.ScenarioError):
        replay_scenarios.resolve(scenario, network)
