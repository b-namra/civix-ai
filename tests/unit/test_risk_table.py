"""road_stretch_risk loads from a file or a table; the app has no model code."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.roadevidence.risk_table import (
    FileRiskSource,
    RiskTableError,
    parse_rows,
    read_file,
)
from app.roadevidence.rules import Status
from app.roadevidence.store import RoadEvidenceBoard

CSV = """road_stretch_id,risk,confidence,assessed
s1,0.9,0.8,2026-07-01T06:00:00Z
s1,0.2,0.8,2026-06-30T06:00:00Z
s2,0.4,0.5,2026-07-01T06:00:00+05:45
"""


def test_csv_and_json_files_load_the_four_columns(tmp_path: Path) -> None:
    csv_file = tmp_path / "risk.csv"
    csv_file.write_text(CSV, encoding="utf-8")
    readings = read_file(csv_file)
    assert [(r.road_stretch_id, r.risk, r.confidence) for r in readings] == [
        ("s1", 0.9, 0.8),
        ("s1", 0.2, 0.8),
        ("s2", 0.4, 0.5),
    ]
    assert readings[0].assessed == datetime(2026, 7, 1, 6, tzinfo=UTC)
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
    assert read_file(json_file)[0].road_stretch_id == "s9"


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
async def test_the_rules_use_the_table_but_it_can_never_close_a_road(tmp_path: Path) -> None:
    now = datetime.now(UTC).isoformat()
    path = tmp_path / "risk.json"
    path.write_text(
        json.dumps([{"road_stretch_id": "s1", "risk": 1.0, "confidence": 1.0, "assessed": now}])
    )
    board = RoadEvidenceBoard(risk=FileRiskSource(path))
    result = await board.assess("s1")
    assert (result.status, result.reasons[0].code) == (Status.CAUTION, "RISK_TABLE")
    assert (await board.assess("other")).status is Status.UNKNOWN
    await board.refresh()
    assert not any(effect.blocked for effect in board.effects())


def test_the_app_contains_no_model_code() -> None:
    forbidden = ("torch", "sklearn", "tensorflow", "onnx", "xgboost", "lightgbm", "keras")
    for source in Path("app/roadevidence").glob("*.py"):
        text = source.read_text(encoding="utf-8")
        for line in text.splitlines():
            if line.lstrip().startswith(("import ", "from ")):
                assert not any(name in line for name in forbidden), (source, line)
