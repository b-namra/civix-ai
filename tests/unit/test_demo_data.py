"""The synthetic demo set: every category, every place visible on the map, all labelled."""

from __future__ import annotations

import math
import uuid
from collections import Counter
from datetime import UTC, datetime
from typing import Any

import pytest

from app import demo_data
from app.domain.enums import ReportCategory
from app.domain.report_categories import REPORT_CATEGORY
from app.overview.heatmap import MIN_CELL_COUNT, Grid
from app.roadevidence.store import RoadEvidenceBoard


def test_the_same_incidents_every_time_in_all_six_categories() -> None:
    first, second = demo_data.incidents(), demo_data.incidents()
    assert first == second
    assert {i.report_category for i in first} == set(ReportCategory)
    for item in first:
        assert REPORT_CATEGORY[item.category] is item.report_category
        assert 0 < item.severity <= 1 and 0 < item.confidence <= 1
    assert len({i.id for i in first}) == len(first)
    assert Counter(i.place for i in first) == Counter(demo_data.PER_HOTSPOT)


def test_every_place_fills_one_map_cell_above_the_floor() -> None:
    grid = Grid.from_settings()
    cells: dict[str, set[tuple[int, int]]] = {}
    for item in demo_data.incidents():
        cell = (math.floor(item.latitude / grid.dlat), math.floor(item.longitude / grid.dlon))
        cells.setdefault(item.place, set()).add(cell)
    for place, found in cells.items():
        assert len(found) == 1, place  # not split by a cell edge
        assert demo_data.PER_HOTSPOT[place] >= MIN_CELL_COUNT


class _Stretch:
    def __init__(self, sid: str) -> None:
        self.id = sid


class _Snap:
    def __init__(self, index: int) -> None:
        self.stretch = index


class _Network:
    """Each demo point snaps to its own stretch."""

    def __init__(self) -> None:
        self.stretches: list[_Stretch] = []

    def snap(self, point: Any, vehicle: Any, blocked: set[int]) -> _Snap:
        self.stretches.append(_Stretch(f"st-{len(self.stretches)}"))
        return _Snap(len(self.stretches) - 1)


@pytest.mark.asyncio
async def test_three_reporters_make_a_road_likely_blocked_and_one_makes_it_caution() -> None:
    board = RoadEvidenceBoard()
    found = await demo_data.seed_road_reports(board, _Network(), datetime.now(UTC))
    statuses = [status for _, _, status in found]
    assert statuses == ["LIKELY_BLOCKED"] * len(demo_data.BLOCKED_AT) + ["CAUTION"] * len(
        demo_data.CAUTION_AT
    )
    items = await board.repository.items_since("st-0", datetime(2000, 1, 1, tzinfo=UTC))
    assert len(items) == 3
    assert all(item.notes and item.notes.startswith(demo_data.DEMO_LABEL) for item in items)
    assert {uuid.UUID(item.reporter) for item in items if item.reporter} == {
        user_id for user_id, _ in demo_data.REPORTERS
    }
