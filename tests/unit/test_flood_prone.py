"""Flood risk in the app: the passability table (gzip, OSM-way ids) is read at
startup, shown as "flood-prone (relative)" scaled by live rain, and stretches the
model did not assess show nothing."""

from __future__ import annotations

import gzip
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.main import app
from app.roadevidence.flood_prone import LABEL, flood_prone
from app.roadevidence.risk_table import FileRiskSource
from app.roadevidence.rules import DEFAULT_PARAMS, RainTotals, RiskReading
from app.routing.osm_network import stretch_id
from app.routing.service import NetworkWayIndex
from tests.unit.test_road_network import MAIN_NODES, MAIN_WAYS
from tests.unit.test_routing_api import _live_service

# Main Road is OSM way 100 (stretches AB, BC, CD); North Lane is way 101.
AB, BC = stretch_id([1, 2]), stretch_id([2, 3])
NORTH = stretch_id([2, 5, 6, 3])
TABLE = """road_stretch_id,risk,confidence,assessed
100-0,0.40,0.50,True
100-1,0.92,0.61,True
101-0,,,False
"""


class Rain:
    def __init__(self, short_mm: float, available: bool = True) -> None:
        self.short_mm, self.available = short_mm, available

    async def totals(self, stretch_id: str, now: datetime, params: object = None) -> RainTotals:
        return RainTotals(self.short_mm, self.short_mm, self.available)

    async def wet_stretches(self, now: datetime, params: object = None) -> list[str]:
        return []


def _table(tmp_path: Path, text: str = TABLE) -> Path:
    path = tmp_path / "road_stretch_risk.csv.gz"
    path.write_bytes(gzip.compress(text.encode()))
    return path


def test_the_view_is_relative_scaled_by_rain_and_empty_when_not_assessed() -> None:
    now = datetime.now(UTC)
    reading = RiskReading("x", 0.92, 0.9, True, now)
    dry = flood_prone(reading, RainTotals(0, 0), DEFAULT_PARAMS)
    assert dry is not None and dry["label"] == LABEL == "flood-prone (relative)"
    assert (dry["percentile"], dry["confidence"]) == (92, 0.65)  # capped at 0.65
    assert dry["active"] is False and dry["weight_now"] == 0
    wet = flood_prone(reading, RainTotals(30, 30), DEFAULT_PARAMS)
    assert wet is not None and wet["rain_scale"] == 1.0 and wet["weight_now"] > 0
    down = flood_prone(reading, RainTotals(30, 30, available=False), DEFAULT_PARAMS)
    assert down is not None and down["rain_available"] is False and down["weight_now"] == 0
    assert "not a probability" in dry["note"]
    assert flood_prone(RiskReading("x", 0.0, 0.0, False, now), None) is None
    assert flood_prone(None, None) is None


@pytest.mark.asyncio
async def test_the_passability_table_matches_map_stretches_by_osm_way(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = _live_service(monkeypatch, MAIN_NODES, MAIN_WAYS)
    source = FileRiskSource(_table(tmp_path), NetworkWayIndex(service))
    status = source.load()
    assert status["id_scheme"] == "osm_way_part" and status["static"] is True
    assert (status["rows"], status["assessed_rows"]) == (3, 2)

    reading = await source.latest(BC)
    assert reading is not None and reading.risk == 0.92  # the way's highest-risk part
    assert reading.confidence == 0.61
    north = await source.latest(NORTH)
    assert north is not None and north.assessed is False  # shows nothing
    # A static ranking doesn't fade: it is current whenever it is read.
    assert datetime.now(UTC) - reading.assessed_at < timedelta(seconds=5)
    assert set(await source.candidates(DEFAULT_PARAMS)) >= {AB, BC}


@pytest.mark.asyncio
async def test_road_status_and_the_map_layer_show_flood_prone_roads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = _live_service(monkeypatch, MAIN_NODES, MAIN_WAYS)
    service.evidence_board.risk = FileRiskSource(_table(tmp_path), NetworkWayIndex(service))
    service.evidence_board.rain = Rain(short_mm=15)  # half the 3-hour reporting threshold

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        status = (await client.get(f"/api/v1/routing/stretches/{BC}/assessment")).json()
        block = status["flood_prone"]
        assert block["label"] == "flood-prone (relative)" and block["percentile"] == 92
        assert block["rain_scale"] == 0.5 and block["active"] is True
        assert any(r["code"] == "RISK_TABLE" for r in status["reasons"])  # the rules agree

        unassessed = (await client.get(f"/api/v1/routing/stretches/{NORTH}/assessment")).json()
        assert unassessed["flood_prone"] is None

        layer = await client.get(
            "/api/v1/routing/flood-prone", params={"bbox": "85.29,27.69,85.31,27.71"}
        )
        assert layer.status_code == 200, layer.text
        body = layer.json()
        assert body["type"] == "FeatureCollection" and body["label"] == "flood-prone (relative)"
        ids = {f["id"] for f in body["features"]}
        assert BC in ids and NORTH not in ids
        feature = next(f for f in body["features"] if f["id"] == BC)
        assert feature["geometry"]["type"] == "LineString"
        assert feature["properties"]["percentile"] == 92

        none_above = await client.get(
            "/api/v1/routing/flood-prone",
            params={"bbox": "85.29,27.69,85.31,27.71", "min_percentile": 95},
        )
        assert none_above.json()["features"] == []
        too_big = await client.get("/api/v1/routing/flood-prone", params={"bbox": "84,27,86,28"})
        assert too_big.status_code == 422

        table = (await client.get("/api/v1/routing/risk-table")).json()
        assert table["loaded"] is True and table["id_scheme"] == "osm_way_part"


def test_routing_ids_still_work_and_bad_files_are_refused(tmp_path: Path) -> None:
    plain = tmp_path / "risk.csv"
    plain.write_text(
        "road_stretch_id,risk,confidence,assessed,assessed_at\n"
        "st-abc,0.5,0.5,true,2026-12-01T00:00:00+00:00\n"
    )
    source = FileRiskSource(plain)
    status = source.load()
    assert status["id_scheme"] == "routing_stretch" and status["static"] is False
    bad = _table(tmp_path, "road_stretch_id,risk\n100-0,0.4\n")
    with pytest.raises(ValueError):
        FileRiskSource(bad).load()
