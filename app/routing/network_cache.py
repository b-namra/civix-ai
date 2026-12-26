"""A prepared copy of the road network on disk, so a restart does not rebuild the graph.

Only the static road map is kept here: nodes, edges and the graph built from them.
Closures, evidence and every other live fact are read from the database on each
request and are never stored in this file. The copy is named after the import
version and a stamp of everything that shapes the graph: the source of every module
the graph code imports (followed through the whole app, not just ``network.py``) and
the value of every setting that code reads, such as the overlap settings. A new
import, or any change to that code or those settings, leaves the old file unused; it
is then replaced, not patched. If the folder can't be read or written, the API logs a
warning and builds the graph without a copy.

The file is written and read only by this program on this computer. It is a Python
pickle, so it must never be fetched from, or shared with, anyone else.
"""

from __future__ import annotations

import ast
import hashlib
import json
import logging
import os
import pickle
import re
import tempfile
from functools import lru_cache
from pathlib import Path

from app.infrastructure.config import settings
from app.routing.network import RoadNetwork

logger = logging.getLogger(__name__)

_APP = Path(__file__).resolve().parents[1]
#: The modules that build the graph: the loader reads the rows, network.py builds it.
_ROOTS = ("app.routing.loader", "app.routing.network")
#: Modules whose code never shapes the graph's contents. Settings are stamped by value
#: instead of by config.py's source, and the database models only describe tables.
_SKIP = ("app.infrastructure", "app.domain.models", "app.domain.core_models")
#: Settings that say where the copy lives, not what is in it.
_NOT_SHAPING = frozenset({"routing_network_cache_dir"})


def _module_file(name: str) -> Path | None:
    parts = name.split(".")
    if parts[0] != "app":
        return None
    base = _APP.joinpath(*parts[1:])
    for candidate in (base.with_suffix(".py"), base / "__init__.py"):
        if candidate.is_file():
            return candidate
    return None


def _imports(tree: ast.AST) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(tree):  # function-level imports count too
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module)
            found.update(f"{node.module}.{alias.name}" for alias in node.names)
    return found


def _settings_read(tree: ast.AST) -> set[str]:
    return {
        node.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "settings"
    }


@lru_cache(maxsize=1)
def shaping_sources() -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The app modules the graph code depends on, and the settings they read."""
    seen: dict[str, Path] = {}
    names: set[str] = set()
    todo = list(_ROOTS)
    while todo:
        name = todo.pop()
        if name in seen or name.startswith(_SKIP):
            continue
        path = _module_file(name)
        if path is None:
            continue
        seen[name] = path
        tree = ast.parse(path.read_bytes())
        names |= _settings_read(tree)
        todo.extend(_imports(tree))
    return tuple(sorted(seen)), tuple(sorted(names - _NOT_SHAPING))


def _code_stamp() -> str:
    """Changes whenever the graph code, or a setting it reads, changes."""
    modules, names = shaping_sources()
    digest = hashlib.sha1(usedforsecurity=False)
    for name in modules:
        path = _module_file(name)
        assert path is not None
        digest.update(name.encode() + b"\0" + path.read_bytes() + b"\0")
    values = {name: getattr(settings, name, None) for name in names}
    digest.update(json.dumps(values, sort_keys=True, default=str).encode())
    return digest.hexdigest()[:12]


def _path(version: str) -> Path | None:
    if not settings.routing_network_cache_dir:
        return None
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", version)
    return Path(settings.routing_network_cache_dir) / f"road-network-{safe}-{_code_stamp()}.pickle"


def _private(path: Path) -> bool:
    """Only this user may have written the file: it is unpickled, so it runs as code."""
    if not hasattr(os, "getuid"):  # not POSIX: no owner to compare
        return True
    info = path.stat()
    return info.st_uid == os.getuid() and not info.st_mode & 0o022


def read(version: str) -> RoadNetwork | None:
    """The prepared copy for this import version, or ``None`` (missing, old or damaged)."""
    path = _path(version)
    if path is None:
        return None
    try:
        if not path.is_file():
            return None
        if not _private(path):
            logger.warning(
                "Prepared road network %s is not private to this user; ignoring it", path.name
            )
            return None
        with path.open("rb") as handle:
            network = pickle.load(handle)  # noqa: S301 - our own file, see the module note
    except Exception as exc:  # a damaged or unreadable copy must never stop the API
        logger.warning("Prepared road network %s is unusable (%s); rebuilding", path.name, exc)
        return None
    if not isinstance(network, RoadNetwork) or network.info.import_version != version:
        return None
    logger.info("Road network read from the prepared copy %s", path.name)
    return network


def write(network: RoadNetwork) -> None:
    """Save the copy for this network's import version; drop copies of older versions."""
    version = network.info.import_version
    path = _path(version) if version else None
    if path is None:
        return
    temp: str | None = None
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".road-network-", suffix=".tmp")
        with os.fdopen(fd, "wb") as handle:
            pickle.dump(network, handle, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(temp, path)  # a reader never sees half a file
        temp = None
        for old in path.parent.glob("road-network-*.pickle"):
            if old != path:
                old.unlink(missing_ok=True)
    except Exception as exc:  # a read-only or full folder: carry on without the copy
        logger.warning(
            "Could not save the prepared road network in %s (%s); the API carries on "
            "without it and rebuilds the graph at each start. Set ROUTING_NETWORK_CACHE_DIR "
            "to a folder this user can write.",
            path.parent,
            exc,
        )
    finally:
        if temp is not None:
            Path(temp).unlink(missing_ok=True)
