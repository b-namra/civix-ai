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
from app.routing.osm_network import stretch_id
from tests.unit.test_road_network import LAT, MAIN_NODES, MAIN_WAYS
from tests.unit.test_routing_api import TRIP, _live_service

FLOOD = "kathmandu_flood_2024_09_28"
BC, CD = stretch_id([2, 3]), stretch_id([3, 4])


def test_the_flood_scenario_cites_officials_and_marks_every_report_synthetic() -> None:
    scenario = replay_scenarios.load(FLOOD)
    start = datetime.fromisoformat(scenario["starts_at"])
    end = datetime.fromisoformat(scenario["ends_at"])
    sources = {s["id"]: s for s in scenario["sources"]}
    assert all(s["url"].startswith("https://") and s["published"] for s in sources.values())
    for closure in scenario["closures"]:
        assert closure["source"] in sources and closure["official_source"]
        assert "paraphrased" in closure["says"]  # not presented as a verbatim quote
        assert start <= datetime.fromisoformat(closure["at"]) <= end
    synthetic = scenario["synthetic_reports"]
    assert synthetic["notice"].startswith("SYNTHETIC")
    for report in synthetic["reports"]:
        assert report["reporter"].startswith("synthetic-")
        assert start <= datetime.fromisoformat(report["at"]) <= end
    # No rain numbers are written into the scenario: they come from Open-Meteo.
    raw = json.dumps(scenario)
    assert "mm_per_hour" not in raw and "hourly" not in raw
    assert "Open-Meteo" in scenario["rain"]["provider"]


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
        "closures": [
            {
                "id": "main-road",
                "at": "2024-09-28T08:00:00+05:45",
                "place": "Main Road",
                "point": {"lat": LAT, "lon": 85.303},
                "official_source": "Police",
                "source": "s1",
            },
            {
                "id": "far-away",
                "at": "2024-09-28T08:00:00+05:45",
                "place": "Off the map",
                "point": {"lat": LAT + 0.1, "lon": 85.5},
                "official_source": "Police",
                "source": "s1",
            },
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
    assert [p["stretch_id"] for p in meta["placed"] if p["kind"] == "OFFICIAL_CLOSURE"] == [BC]
    assert [o["id"] for o in meta["off_map"]] == ["far-away"]
    assert meta["synthetic_notice"].startswith("SYNTHETIC")
    assert meta["rain"]["loaded"] is True and meta["rain"]["hours"] == 12

    frames = body["frames"]
    before = next(f for f in frames if f["at"].startswith("2024-09-28T07:10"))
    after = next(f for f in frames if f["at"].startswith("2024-09-28T08:00"))
    assert before["stretches"][BC]["status"] != "CLOSED"
    assert after["stretches"][BC]["status"] == "CLOSED"
    assert before["stretches"][CD]["status"] == "LIKELY_BLOCKED"  # two synthetic reports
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
