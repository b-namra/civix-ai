"""Loading road_stretch_risk from a file: checks, formats and reloads."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from app.evidence.risk_table import FileRiskTable, RiskTableError, parse_file, parse_rows

pytestmark = pytest.mark.timeout(30)

GOOD = (
    "road_stretch_id,risk,confidence,assessed\n"
    "st-a,0.8,0.7,2026-07-14T06:00:00+05:45\n"
    "st-b,0.1,0.9,2026-07-14T00:15:00Z\n"
)


def test_csv_and_json_give_the_same_rows(tmp_path: Path) -> None:
    csv_file = tmp_path / "risk.csv"
    csv_file.write_text(GOOD)
    json_file = tmp_path / "risk.json"
    json_file.write_text(
        json.dumps(
            {
                "rows": [
                    {
                        "road_stretch_id": "st-a",
                        "risk": 0.8,
                        "confidence": 0.7,
                        "assessed": "2026-07-14T06:00:00+05:45",
                    },
                    {
                        "road_stretch_id": "st-b",
                        "risk": 0.1,
                        "confidence": 0.9,
                        "assessed": "2026-07-14T00:15:00Z",
                    },
                ]
            }
        )
    )
    from_csv = [(r.road_stretch_id, r.risk, r.confidence, r.assessed) for r in parse_file(csv_file)]
    from_json = [
        (r.road_stretch_id, r.risk, r.confidence, r.assessed) for r in parse_file(json_file)
    ]
    assert from_csv == from_json
    assert from_csv[0][3].utcoffset() is not None


def test_every_problem_is_listed_at_once() -> None:
    with pytest.raises(RiskTableError) as caught:
        parse_rows(
            [
                {
                    "road_stretch_id": "st-a",
                    "risk": 1.5,
                    "confidence": 0.5,
                    "assessed": "2026-07-14T06:00:00Z",
                },
                {
                    "road_stretch_id": "st-b",
                    "risk": 0.5,
                    "confidence": "x",
                    "assessed": "2026-07-14T06:00:00Z",
                },
                {
                    "road_stretch_id": "st-c",
                    "risk": 0.5,
                    "confidence": 0.5,
                    "assessed": "2026-07-14T06:00:00",
                },
                {
                    "road_stretch_id": "st-a",
                    "risk": 0.5,
                    "confidence": 0.5,
                    "assessed": "2026-07-14T06:00:00Z",
                },
                {
                    "road_stretch_id": "",
                    "risk": 0.5,
                    "confidence": 0.5,
                    "assessed": "2026-07-14T06:00:00Z",
                },
            ]
        )
    assert len(caught.value.problems) >= 4


def test_bad_files_are_refused(tmp_path: Path) -> None:
    missing = tmp_path / "missing.csv"
    missing.write_text("road_stretch_id,risk\nst-a,0.5\n")
    with pytest.raises(RiskTableError, match="missing"):
        parse_file(missing)
    other = tmp_path / "risk.xlsx"
    other.write_text("x")
    with pytest.raises(RiskTableError):
        parse_file(other)


async def test_the_file_table_reloads_only_when_the_file_changes(tmp_path: Path) -> None:
    file = tmp_path / "risk.csv"
    file.write_text(GOOD)
    table = FileRiskTable(file)
    first = await table.load()
    assert set(first) == {"st-a", "st-b"}
    file.write_text(GOOD.replace("0.8,0.7", "0.3,0.7") + "st-c,0.9,0.9,2026-07-14T06:00:00Z\n")
    stat = file.stat()
    os.utime(file, (stat.st_atime, stat.st_mtime + 5))
    second = await table.load()
    assert second["st-a"].risk == 0.3 and "st-c" in second
