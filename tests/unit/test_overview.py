"""The overview's pure parts: the privacy floor of the heatmap, the forecast check."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from app.overview import forecast, roads
from app.overview.forecast import LABEL, UNAVAILABLE, ForecastCache
from app.overview.heatmap import MIN_CELL_COUNT, Grid, aggregate
from app.rain.grid import cells

NOW = datetime(2026, 12, 22, 6, 0, tzinfo=UTC)


def test_cells_under_three_are_hidden_and_no_cell_names_an_incident() -> None:
    grid = Grid(350.0, 0.003, 0.0034)
    rows = [
        (100, 200, "POTHOLE", 2),
        (100, 200, "FLOOD", 1),  # 3 in all: shown
        (101, 200, "POTHOLE", 2),  # 2: hidden
        (102, 200, "SINKHOLE", 1),  # 1: hidden
        (103, 200, "POTHOLE", 9),
    ]
    result = aggregate(rows, grid)
    assert result["min_cell_count"] == MIN_CELL_COUNT == 3
    assert [c["count"] for c in result["cells"]] == [9, 3]
    assert result["hidden_cells"] == 2
    shown = result["cells"][1]
    assert shown["by_category"] == {"FLOOD": 1, "POTHOLE": 2}
    assert set(shown) == {"cell_id", "center", "bounds", "count", "by_category", "intensity"}
    # The centre is the cell's own centre, not where any incident is.
    assert shown["center"] == {"lat": round(100.5 * 0.003, 5), "lon": round(200.5 * 0.0034, 5)}
    assert result["cells"][0]["intensity"] == 1.0 and 0 < shown["intensity"] < 1


def test_an_empty_map_has_no_cells() -> None:
    assert aggregate([], Grid(350.0, 0.003, 0.0034))["cells"] == []


def _hourly(per_cell: list[list[float]]) -> list[dict[str, Any]]:
    times = [(NOW + timedelta(hours=h + 1)).strftime("%Y-%m-%dT%H:%M") for h in range(24)]
    return [{"hourly": {"time": times, "precipitation": values}} for values in per_cell]


def _cache(handler: Any) -> ForecastCache:
    transport = httpx.MockTransport(handler)
    return ForecastCache(
        client_factory=lambda: httpx.AsyncClient(transport=transport), clock=lambda: NOW
    )


@pytest.mark.asyncio
async def test_forecast_lists_only_cells_above_the_reporting_thresholds() -> None:
    grid = cells()
    dry = [0.0] * 24
    burst = [0.0] * 10 + [12.0, 11.0, 9.0] + [0.0] * 11  # 32 mm in 3 h
    steady = [2.2] * 24  # 52.8 mm in 24 h, never 30 in 3 h
    per_cell = [dry] * len(grid)
    per_cell[0], per_cell[1] = burst, steady
    asked: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        return httpx.Response(200, json=_hourly(per_cell))

    cache = _cache(handler)
    result = await cache.get()
    assert result["available"] is True and result["message"] is None
    assert result["label"] == LABEL == "forecast rain above reporting threshold"
    assert "not a flood prediction" in result["note"]
    by_cell = {w["cell_id"]: w for w in result["warnings"]}
    assert set(by_cell) == {grid[0].cell_id, grid[1].cell_id}
    assert by_cell[grid[0].cell_id]["peak_3h_mm"] == 32.0
    assert by_cell[grid[0].cell_id]["above"] == ["30 mm in 3 h"]
    assert by_cell[grid[0].cell_id]["peak_3h_starts_at"] == NOW + timedelta(hours=10)
    assert by_cell[grid[1].cell_id]["above"] == ["50 mm in 24 h"]
    assert asked[0].url.params["forecast_hours"] == "24"
    await cache.get()
    assert len(asked) == 1  # kept, not asked again


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(503, text="down"),
        httpx.Response(200, text="not json"),
        httpx.Response(200, json=[{"hourly": {}}]),  # wrong number of places
    ],
)
async def test_a_failed_forecast_says_so_and_warns_about_nothing(answer: httpx.Response) -> None:
    cache = _cache(lambda request: answer)
    result = await cache.get()
    assert result["available"] is False
    assert result["message"] == UNAVAILABLE
    assert result["warnings"] == [] and result["last_success_at"] is None


@pytest.mark.asyncio
async def test_an_old_forecast_is_not_shown_once_the_feed_fails() -> None:
    state = {"ok": True}
    wet = [[20.0] * 24] * len(cells())

    def handler(request: httpx.Request) -> httpx.Response:
        if state["ok"]:
            return httpx.Response(200, json=_hourly(wet))
        raise httpx.ConnectError("no route")

    cache = _cache(handler)
    first = await cache.get()
    assert first["available"] and first["warnings"]
    state["ok"] = False
    cache._until = 0.0  # the cached answer has expired
    second = await cache.get()
    assert second["available"] is False and second["warnings"] == []
    assert second["last_success_at"] == NOW
    assert timedelta(minutes=5) >= forecast.RETRY_AFTER


class _Stretch:
    def __init__(self, sid: str, coords: list[tuple[float, float]], length: float) -> None:
        self.id, self.coords, self.length_m = sid, coords, length


class _Network:
    def __init__(self, stretches: list[_Stretch]) -> None:
        self.stretches = stretches
        self.stretch_index = {s.id: i for i, s in enumerate(stretches)}

    def road_name(self, index: int) -> str:
        return f"Road {index}"


def test_road_layer_is_worst_first_light_and_dry_flood_prone_roads_stay_off_it() -> None:
    long_line = [(85.3 + i * 1e-4, 27.7) for i in range(100)]
    network = _Network(
        [
            _Stretch("a", long_line, 1000.0),
            _Stretch("b", [(85.31, 27.7), (85.32, 27.7)], 500.0),
            _Stretch("c", [(85.33, 27.7), (85.34, 27.7)], 250.0),
            _Stretch("d", [(85.35, 27.7), (85.36, 27.7)], 2000.0),
        ]
    )
    official = {"b": roads.RoadState("b", "CLOSED")}
    verdicts = {"a": "CAUTION", "b": "CAUTION"}
    flood = {
        "c": roads.RoadState("c", roads.FLOOD_PRONE, rain_scale=0.5, percentile=91),
        "d": roads.RoadState("d", roads.FLOOD_PRONE, rain_scale=0.0, percentile=85),
    }
    states, flood = roads.combine(official, verdicts, flood)
    assert {s: v.status for s, v in states.items()} == {
        "b": "CLOSED",  # the official closure wins over the reported caution
        "a": "CAUTION",
        "c": roads.FLOOD_PRONE,  # raining on it
    }
    rain = roads.RainNow(True, {}, NOW, NOW)
    lengths = {s.id: s.length_m for s in network.stretches}
    summary = roads.summary(states, flood, lengths.get, rain)
    assert summary["CLOSED"] == {"count": 1, "km": 0.5}
    assert summary["CAUTION"] == {"count": 1, "km": 1.0}
    assert summary["LIKELY_BLOCKED"] == {"count": 0, "km": 0.0}
    fp = summary["FLOOD_PRONE"]
    assert (fp["count"], fp["km"], fp["raining_count"], fp["raining_km"]) == (2, 2.25, 1, 0.25)
    assert fp["rain_weighted_km"] == 0.12 and fp["label"] == "flood-prone (relative)"

    layer = roads.layer(network, states)
    assert [f["properties"]["status"] for f in layer["features"]] == [
        "CLOSED",
        "CAUTION",
        "FLOOD_PRONE",
    ]
    assert len(layer["features"][1]["geometry"]["coordinates"]) == roads.LAYER_MAX_POINTS
    assert layer["features"][1]["geometry"]["coordinates"][-1] == [85.3099, 27.7]
    assert "d" not in json.dumps(layer["features"][2]["id"])


def test_without_the_road_network_counts_stay_and_kilometres_go() -> None:
    states = {"x": roads.RoadState("x", "LIKELY_BLOCKED")}
    summary = roads.summary(states, {}, None, roads.RainNow(False, {}, None, None))
    assert summary["LIKELY_BLOCKED"] == {"count": 1, "km": None}
    assert summary["FLOOD_PRONE"]["rain_available"] is False
