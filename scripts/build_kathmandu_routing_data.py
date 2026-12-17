#!/usr/bin/env python3
"""Import the Kathmandu Valley road network from an OpenStreetMap XML file.

Typical use, with a file you already downloaded::

    python scripts/build_kathmandu_routing_data.py --osm-file kathmandu-valley.osm.gz

Or download it first from Overpass (needs network access)::

    python scripts/build_kathmandu_routing_data.py --download kathmandu-valley.osm.gz

The import runs in one database transaction: if it fails, the previous map is
left untouched. Roads, rivers and facilities come only from the file; nothing
is invented. Speeds are estimates from configuration, capped by OSM maxspeed.
"""

from __future__ import annotations

import argparse
import asyncio
import gzip
import json
import shutil
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

from app.infrastructure.config import settings
from app.routing.importer import (
    ATTRIBUTION,
    Bounds,
    import_version_for,
    overpass_query,
    stretches_in_bounds,
    write_network,
)
from app.routing.osm_network import build_stretches, parse_osm_xml

OVERPASS_URL = "https://overpass-api.de/api/interpreter"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    bounds = settings.routing_import_bounds
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--osm-file", type=Path, help="OSM XML file (.osm or .osm.gz) to import")
    source.add_argument(
        "--download", type=Path, help="download the valley from Overpass to this path, then import"
    )
    parser.add_argument("--west", type=float, default=bounds["west"])
    parser.add_argument("--south", type=float, default=bounds["south"])
    parser.add_argument("--east", type=float, default=bounds["east"])
    parser.add_argument("--north", type=float, default=bounds["north"])
    parser.add_argument("--overpass-url", default=OVERPASS_URL)
    parser.add_argument("--dry-run", action="store_true", help="parse and count, write nothing")
    parser.add_argument(
        "--manifest",
        type=Path,
        default=Path("data/generated/kathmandu-routing-manifest.json"),
    )
    args = parser.parse_args(argv)
    if not (args.west < args.east and args.south < args.north):
        parser.error("bounds must satisfy west < east and south < north")
    return args


def download(bounds: Bounds, target: Path, url: str) -> None:
    body = urllib.parse.urlencode({"data": overpass_query(bounds)}).encode()
    request = urllib.request.Request(url, data=body, headers={"User-Agent": "civix-importer"})
    target.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(request, timeout=600) as response:
        if target.suffix == ".gz":
            with gzip.open(target, "wb") as out:
                shutil.copyfileobj(response, out)
        else:
            with target.open("wb") as plain:
                shutil.copyfileobj(response, plain)


async def run(args: argparse.Namespace) -> dict[str, object]:
    bounds = Bounds(args.west, args.south, args.east, args.north)
    path: Path = args.osm_file or args.download
    if args.download:
        print(f"Downloading {bounds.as_dict()} from {args.overpass_url} ...", flush=True)
        download(bounds, path, args.overpass_url)
    started = time.perf_counter()
    extract = parse_osm_xml(path)
    version = import_version_for(path, extract.osm_base)
    print(f"Parsed {len(extract.roads)} road ways in {time.perf_counter() - started:.1f}s")

    if args.dry_run:
        stretches = stretches_in_bounds(build_stretches(extract), bounds)
        counts: dict[str, int] = {
            "junctions": len({n for s in stretches for n in (s.start, s.end)}),
            "stretches": len(stretches),
        }
    else:
        from app.infrastructure.database import get_session_factory

        async with get_session_factory()() as session:
            try:
                result = await write_network(
                    session,
                    extract,
                    bounds=bounds,
                    import_version=version,
                    source_file=path.name,
                )
                await session.commit()
            except BaseException:
                await session.rollback()
                print("Import failed; the previous map was left unchanged.", file=sys.stderr)
                raise
        counts = result.counts
    manifest: dict[str, object] = {
        "source": "OpenStreetMap",
        "attribution": ATTRIBUTION,
        "import_version": version,
        "osm_base": extract.osm_base.isoformat() if extract.osm_base else None,
        "source_file": path.name,
        "bounds": bounds.as_dict(),
        "counts": counts,
        "speeds": "ESTIMATES from configuration, capped by OSM maxspeed where tagged",
        "dry_run": args.dry_run,
        "seconds": round(time.perf_counter() - started, 1),
    }
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    args.manifest.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> None:
    print(json.dumps(asyncio.run(run(parse_args(argv))), indent=2))


if __name__ == "__main__":
    main()
