"""Road network start-up: one load at a time, a prepared copy on disk, and an overview
that never waits for the map and never reads "still loading" as "no closures"."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from app.infrastructure.config import settings
from app.overview import roads
from app.overview.build import OverviewCache
from app.roadevidence.risk_table import RiskReading
from app.routing import network_cache
from app.routing.demo import build_demo_topology
from app.routing.engine import InMemoryRoutingEngine
from app.routing.network import NetworkInfo, RoadNetwork
from app.routing.service import LiveNetworkProvider


def _network(version: str = "v1") -> RoadNetwork:
    nodes, edges = build_demo_topology()
    engine = InMemoryRoutingEngine(
        nodes, edges, NetworkInfo(source="SIMULATED_DEMO", import_version=version)
    )
    return engine.network


@pytest.fixture
def cache_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(settings, "routing_network_cache_dir", str(tmp_path))
    return tmp_path


def test_the_prepared_copy_round_trips_and_is_tied_to_the_import_version(cache_dir: Path) -> None:
    network = _network("v1")
    assert network_cache.read("v1") is None
    network_cache.write(network)
    again = network_cache.read("v1")
    assert again is not None and len(again.stretches) == len(network.stretches)
    assert network_cache.read("v2") is None  # a new import never uses the old copy
    network_cache.write(_network("v2"))
    assert [p.name for p in cache_dir.glob("road-network-*.pickle")] != []
    assert network_cache.read("v1") is None  # the older copy was dropped


def test_a_damaged_copy_is_ignored_not_fatal(cache_dir: Path) -> None:
    network_cache.write(_network("v1"))
    for file in cache_dir.glob("road-network-*.pickle"):
        file.write_bytes(b"not a pickle")
    assert network_cache.read("v1") is None


def test_the_copy_can_be_turned_off(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(settings, "routing_network_cache_dir", "")
    network_cache.write(_network("v1"))
    assert network_cache.read("v1") is None and list(tmp_path.iterdir()) == []


async def test_many_callers_cause_one_load_and_none_wait_to_ask_if_it_is_ready() -> None:
    loads = 0
    gate = asyncio.Event()

    async def latest() -> str | None:
        return "v1"

    async def load() -> RoadNetwork:
        nonlocal loads
        loads += 1
        await gate.wait()
        return _network("v1")

    provider = LiveNetworkProvider(load, latest)
    assert provider.network is None and provider.loading  # not started yet counts as loading
    provider.start()
    provider.start()  # a second start does nothing
    waiting = [asyncio.create_task(provider.get()) for _ in range(5)]
    await asyncio.sleep(0.05)
    assert provider.loading and provider.network is None  # asking never blocks
    gate.set()
    results = await asyncio.gather(*waiting)
    assert loads == 1 and all(r is results[0] for r in results)
    assert provider.state == "ready" and not provider.loading


async def test_with_no_import_the_provider_says_missing_not_loading() -> None:
    async def latest() -> str | None:
        return None

    async def load() -> None:
        raise AssertionError("nothing to load")

    provider = LiveNetworkProvider(load, latest)
    provider.start()
    await asyncio.sleep(0.05)
    assert provider.state == "missing" and not provider.loading


class _Stretch:
    def __init__(self, sid: str) -> None:
        self.id = sid


class _Net:
    def __init__(self, n: int) -> None:
        self.stretches = [_Stretch(f"s{i}") for i in range(n)]


class _OneQueryRisk:
    def __init__(self) -> None:
        self.many = 0

    async def latest(self, stretch_id: str) -> RiskReading | None:
        raise AssertionError("must not ask stretch by stretch")

    async def latest_many(self) -> dict[str, RiskReading]:
        self.many += 1
        now = datetime.now(UTC)
        return {
            "s3": RiskReading("s3", 0.99, 0.9, True, now),
            "s4": RiskReading("s4", 0.01, 0.9, True, now),
            "s5": RiskReading("s5", 0.99, 0.9, False, now),
        }


async def test_the_flood_ranking_asks_the_database_once_not_once_per_stretch() -> None:
    roads._ranked = None
    risk = _OneQueryRisk()
    found = await roads._flood_prone_ranked(_Net(10), risk)
    assert risk.many == 1 and [index for index, _ in found] == [3]
    roads._ranked = None


async def test_a_still_loading_overview_is_not_remembered() -> None:
    cache = OverviewCache()
    calls = 0

    async def make() -> dict[str, Any]:
        nonlocal calls
        calls += 1
        return {"roads": {"loading": calls == 1}}

    first = await cache.get(("k",), make)
    second = await cache.get(("k",), make)
    third = await cache.get(("k",), make)
    assert first["roads"]["loading"] and not second["roads"]["loading"]
    assert third is second and calls == 2


async def test_a_loading_answer_is_marked_no_store_so_browsers_ask_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from fastapi import Response

    from app.api.routes import overview as route

    async def fake_get(key: Any, make: Any) -> dict[str, Any]:
        return {"roads": {"loading": state["loading"]}}

    state = {"loading": True}
    monkeypatch.setattr(route.overview_cache, "get", fake_get)
    for loading, expected in ((True, "no-store"), (False, "public, max-age=")):
        state["loading"] = loading
        response = Response()
        await route.city_overview(response, None, "7d", True, None)  # type: ignore[arg-type]
        assert response.headers["cache-control"].startswith(expected)
