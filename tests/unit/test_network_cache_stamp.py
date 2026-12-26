"""The prepared road map copy is replaced whenever anything that shapes the graph
changes, and a folder that can't be written never stops the API."""

from __future__ import annotations

import logging
import pickle
from pathlib import Path

import pytest

from app.infrastructure.config import settings
from app.routing import network_cache
from tests.unit.test_network_startup import _network


@pytest.fixture
def cache_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "cache"
    monkeypatch.setattr(settings, "routing_network_cache_dir", str(folder))
    return folder


def test_the_stamp_covers_all_graph_code_and_the_settings_it_reads() -> None:
    modules, names = network_cache.shaping_sources()
    for module in ("app.routing.network", "app.routing.loader", "app.routing.types"):
        assert module in modules
    assert {
        "routing_overlap_tolerance_m",
        "routing_overlap_min_length_m",
        "routing_overlap_junction_clearance_m",
    } <= set(names)
    assert "routing_network_cache_dir" not in names  # where the copy lives, not what's in it
    assert not any(m.startswith("app.infrastructure") for m in modules)


def test_a_changed_overlap_setting_leaves_the_old_copy_unused(
    cache_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    network_cache.write(_network("v1"))
    assert network_cache.read("v1") is not None
    monkeypatch.setattr(
        settings, "routing_overlap_tolerance_m", settings.routing_overlap_tolerance_m + 1.0
    )
    assert network_cache.read("v1") is None


def test_changed_loading_code_leaves_the_old_copy_unused(
    cache_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    network_cache.write(_network("v1"))
    real = network_cache._module_file
    edited = tmp_path / "types.py"
    original = real("app.routing.types")
    assert original is not None
    edited.write_bytes(original.read_bytes() + b"\n# changed\n")
    monkeypatch.setattr(
        network_cache,
        "_module_file",
        lambda name: edited if name == "app.routing.types" else real(name),
    )
    assert network_cache.read("v1") is None


def test_a_folder_that_cant_be_written_logs_a_warning_and_carries_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    blocker = tmp_path / "a-file"
    blocker.write_text("not a folder")
    monkeypatch.setattr(settings, "routing_network_cache_dir", str(blocker / "cache"))
    with caplog.at_level(logging.WARNING, logger="app.routing.network_cache"):
        network_cache.write(_network("v1"))  # no exception
    assert "carries on without it" in caplog.text
    assert network_cache.read("v1") is None


def test_a_failed_save_leaves_no_half_written_file(
    cache_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: object, **__: object) -> None:
        raise pickle.PicklingError("cannot")

    monkeypatch.setattr(network_cache.pickle, "dump", broken)
    network_cache.write(_network("v1"))
    assert list(cache_dir.iterdir()) == []


def test_a_copy_others_can_write_is_not_read(cache_dir: Path) -> None:
    network_cache.write(_network("v1"))
    for file in cache_dir.glob("road-network-*.pickle"):
        file.chmod(0o666)
    assert network_cache.read("v1") is None
