"""A prepared copy of the road network on disk, so a restart does not rebuild the graph.

Only the static road map is kept here: nodes, edges and the graph built from them.
Closures, evidence and every other live fact are read from the database on each
request and are never stored in this file. The copy is named after the import
version, and after the code that builds the graph, so a new import (or a change to
the graph code) leaves the old file unused; it is then replaced, not patched.

The file is written and read only by this program on this computer. It is a Python
pickle, so it must never be fetched from, or shared with, anyone else.
"""

from __future__ import annotations

import hashlib
import logging
import os
import pickle
import re
import tempfile
from pathlib import Path

from app.infrastructure.config import settings
from app.routing.network import RoadNetwork

logger = logging.getLogger(__name__)

_CODE = Path(__file__).with_name("network.py")


def _code_stamp() -> str:
    return hashlib.sha1(_CODE.read_bytes(), usedforsecurity=False).hexdigest()[:10]


def _path(version: str) -> Path | None:
    if not settings.routing_network_cache_dir:
        return None
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", version)
    return Path(settings.routing_network_cache_dir) / f"road-network-{safe}-{_code_stamp()}.pickle"


def read(version: str) -> RoadNetwork | None:
    """The prepared copy for this import version, or ``None`` (missing, old or damaged)."""
    path = _path(version)
    if path is None or not path.is_file():
        return None
    try:
        with path.open("rb") as handle:
            network = pickle.load(handle)  # noqa: S301 - our own file, see the module note
    except Exception as exc:  # a damaged copy must never stop the API from starting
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
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".road-network-", suffix=".tmp")
        with os.fdopen(fd, "wb") as handle:
            pickle.dump(network, handle, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(temp, path)  # a reader never sees half a file
        for old in path.parent.glob("road-network-*.pickle"):
            if old != path:
                old.unlink(missing_ok=True)
    except OSError as exc:
        logger.warning("Could not save the prepared road network: %s", exc)
