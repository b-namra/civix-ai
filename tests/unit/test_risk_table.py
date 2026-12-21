"""road_stretch_risk loads from a file or a table; the app has no model code."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.roadevidence.rain import RainLedger
from app.roadevidence.risk_table import (
    FileRiskSource,
    RiskTableError,
    parse_rows,
    read_file,
)
from app.roadevidence.rules import Params, RainTotals, RiskReading, Status, assess, rain_scale
from app.roadevidence.store import RoadEvidenceBoard

CSV = """road_stretch_id,risk,confidence,assessed,assessed_at
s1,0.9,0.8,true,2026-07-01T06:00:00Z
s1,0.2,0.8,true,2026-06-30T06:00:00Z
s2,0.4,0.5,true,2026-07-01T06:00:00+05:45
s3,,,false,2026-07-01T06:00:00Z
"""


def test_csv_and_json_files_load_the_four_columns(tmp_path: Path) -> None:
    csv_file = tmp_path / "risk.csv"
    csv_file.write_text(CSV, encoding="utf-8")
    readings = read_file(csv_file)
    assert [(r.road_stretch_id, r.risk, r.confidence) for r in readings] == [
        ("s1", 0.9, 0.8),
        ("s1", 0.2, 0.8),
        ("s2", 0.4, 0.5),
        ("s3", 0.0, 0.0),
    ]
    assert readings[0].assessed is True
    assert readings[0].assessed_at == datetime(2026, 7, 1, 6, tzinfo=UTC)
    assert readings[3].assessed is False  # not assessed: no risk or confidence needed
    json_file = tmp_path / "risk.json"
    json_file.write_text(
        json.dumps(
            [
                {
                    "road_stretch_id": "s9",
                    "risk": 0.1,
                    "confidence": 1,
                    "assessed": "2026-07-01T00:00:00Z",
                }
            ]
        )
    )
    # An older file with a time in "assessed" still loads, as assessed at that time.
    [old] = read_file(json_file)
    assert (old.road_stretch_id, old.assessed) == ("s9", True)
    assert old.assessed_at == datetime(2026, 7, 1, tzinfo=UTC)
    # With no time at all, the time of loading is used.
    loaded = datetime(2026, 7, 2, tzinfo=UTC)
    [fresh] = parse_rows(
        [{"road_stretch_id": "s8", "risk": 0.3, "confidence": 0.4, "assessed": "yes"}],
        loaded_at=loaded,
    )
    assert fresh.assessed_at == loaded


def test_bad_rows_are_all_reported_not_skipped() -> None:
    rows = [
        {
            "road_stretch_id": "ok",
            "risk": 0.5,
            "confidence": 0.5,
            "assessed": "2026-07-01T00:00:00Z",
        },
        {"road_stretch_id": "", "risk": 0.5, "confidence": 0.5, "assessed": "2026-07-01T00:00:00Z"},
        {
            "road_stretch_id": "a",
            "risk": 1.5,
            "confidence": 0.5,
            "assessed": "2026-07-01T00:00:00Z",
        },
        {
            "road_stretch_id": "b",
            "risk": "high",
            "confidence": 0.5,
            "assessed": "2026-07-01T00:00:00Z",
        },
        {"road_stretch_id": "c", "risk": 0.5, "confidence": 0.5, "assessed": "2026-07-01T00:00:00"},
        {"road_stretch_id": "d", "risk": 0.5, "confidence": 0.5},
        {
            "road_stretch_id": "e",
            "risk": float("nan"),
            "confidence": 0.5,
            "assessed": "2026-07-01T00:00:00Z",
        },
    ]
    with pytest.raises(RiskTableError) as caught:
        parse_rows(rows)
    problems = caught.value.problems
    assert len(problems) == 6 and problems[0].startswith("row 2")
    assert any("time zone" in p for p in problems)


def test_unknown_file_types_are_refused(tmp_path: Path) -> None:
    other = tmp_path / "risk.xlsx"
    other.write_bytes(b"")
    with pytest.raises(RiskTableError):
        read_file(other)


@pytest.mark.asyncio
async def test_file_source_gives_the_newest_reading_and_reloads_on_change(tmp_path: Path) -> None:
    path = tmp_path / "risk.csv"
    path.write_text(CSV, encoding="utf-8")
    source = FileRiskSource(path)
    newest = await source.latest("s1")
    assert newest is not None and newest.risk == 0.9
    assert await source.latest("missing") is None

    path.write_text(CSV.replace("s1,0.9", "s1,0.1"), encoding="utf-8")
    stat = path.stat()
    os.utime(path, (stat.st_atime + 5, stat.st_mtime + 5))
    changed = await source.latest("s1")
    assert changed is not None and changed.risk == 0.1


@pytest.mark.asyncio
async def test_the_rules_use_the_table_only_while_it_rains_and_never_close_a_road(
    tmp_path: Path,
) -> None:
    now = datetime.now(UTC)
    path = tmp_path / "risk.json"
    path.write_text(
        json.dumps(
            [
                {
                    "road_stretch_id": s,
                    "risk": 1.0,
                    "confidence": 1.0,
                    "assessed": flag,
                    "assessed_at": now.isoformat(),
                }
                for s, flag in (("s1", True), ("s2", False))
            ]
        )
    )
    rain = RainLedger()
    board = RoadEvidenceBoard(risk=FileRiskSource(path), rain=rain, clock=lambda: now)
    # No rain: the risk table has no effect at all.
    dry = await board.assess("s1")
    assert (dry.status, dry.reasons[0].code) == (Status.UNKNOWN, "RISK_NO_RAIN")
    await board.refresh()
    assert board.effects() == []

    for stretch in ("s1", "s2"):
        rain.set_rate(stretch, now - timedelta(hours=2), 20.0)  # 40 mm in the last 3 h
    wet = await board.assess("s1")
    assert (wet.status, wet.reasons[0].code) == (Status.CAUTION, "RISK_TABLE")
    # The file says confidence 1.0, but the index is relative and ignores rain: capped.
    assert "confidence 0.65" in wet.reasons[0].text
    assert wet.inputs["rain_scale"] == 1.0
    # A row the model did not assess carries no signal, rain or not.
    unassessed = await board.assess("s2")
    assert (unassessed.status, unassessed.reasons[0].code) == (
        Status.UNKNOWN,
        "RISK_NOT_ASSESSED",
    )
    assert (await board.assess("other")).status is Status.UNKNOWN
    await board.refresh()
    assert board.effects() and not any(effect.blocked for effect in board.effects())


def test_light_rain_scales_the_risk_down_and_the_windows_both_count() -> None:
    params = Params()
    assert rain_scale(None, params) == 0.0
    assert rain_scale(RainTotals(0.0, 0.0), params) == 0.0
    assert rain_scale(RainTotals(15.0, 15.0), params) == 0.5  # half the 3 h full-effect total
    assert rain_scale(RainTotals(0.0, 50.0), params) == 1.0  # a long soaking counts too
    assert rain_scale(RainTotals(0.0, 25.0), params) == 0.5
    reading = RiskReading("s", 1.0, 1.0, True, datetime(2026, 7, 1, tzinfo=UTC))
    at = datetime(2026, 7, 1, 1, tzinfo=UTC)
    light = assess("s", at, risk=reading, rain=RainTotals(6.0, 6.0))
    heavy = assess("s", at, risk=reading, rain=RainTotals(30.0, 30.0))
    weight = {r.code: r.weight for r in light.reasons}
    assert 0 < weight["RISK_TABLE"] < {r.code: r.weight for r in heavy.reasons}["RISK_TABLE"]


def test_the_app_contains_no_model_code() -> None:
    forbidden = ("torch", "sklearn", "tensorflow", "onnx", "xgboost", "lightgbm", "keras")
    for source in Path("app/roadevidence").glob("*.py"):
        text = source.read_text(encoding="utf-8")
        for line in text.splitlines():
            if line.lstrip().startswith(("import ", "from ")):
                assert not any(name in line for name in forbidden), (source, line)
