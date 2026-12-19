#!/usr/bin/env python3
"""Import searchable places and road names from an OpenStreetMap XML file.

With the road map you already have (roads, junctions, hospitals, schools,
colleges, police)::

    python scripts/import_places.py --osm-file kathmandu-valley.osm.gz

For areas, neighbourhoods, temples and other landmarks too, download a wider
extract from Overpass first (needs network access)::

    python scripts/import_places.py --download data/generated/kathmandu-places.osm.gz

The import runs in one transaction: if it fails, the previous places stay.
Every result comes from a named object in the file; nothing is invented.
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
from app.places.osm_places import parse_places
from app.routing.importer import ATTRIBUTION, Bounds, import_version_for

OVERPASS_URL = "https://overpass-api.de/api/interpreter"


def overpass_places_query(bounds: Bounds) -> str:
    """Named roads plus every named place, facility and landmark in the box."""
    box = f"{bounds.south},{bounds.west},{bounds.north},{bounds.east}"
    return (
        "[out:xml][timeout:300];("
        f'way["highway"]["name"]({box});'
        f'node["place"]["name"]({box});'
        f'node["junction"]["name"]({box});'
        f'node["highway"~"^(traffic_signals|mini_roundabout)$"]["name"]({box});'
        f'nwr["amenity"]["name"]({box});'
        f'nwr["tourism"]["name"]({box});'
        f'nwr["historic"]["name"]({box});'
        f'nwr["leisure"~"^(park|stadium|garden)$"]["name"]({box});'
        f'nwr["office"="government"]["name"]({box});'
        f'nwr["aeroway"="aerodrome"]["name"]({box});'
        f'nwr["shop"]["name"]({box});'
        ");(._;>;);out body;"
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    bounds = settings.routing_import_bounds
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--osm-file", type=Path, help="OSM XML file (.osm or .osm.gz)")
    source.add_argument("--download", type=Path, help="download places from Overpass to this path")
    parser.add_argument("--west", type=float, default=bounds["west"])
    parser.add_argument("--south", type=float, default=bounds["south"])
    parser.add_argument("--east", type=float, default=bounds["east"])
    parser.add_argument("--north", type=float, default=bounds["north"])
    parser.add_argument("--overpass-url", default=OVERPASS_URL)
    parser.add_argument("--dry-run", action="store_true", help="parse and count, write nothing")
    return parser.parse_args(argv)


def download(bounds: Bounds, target: Path, url: str) -> None:
    body = urllib.parse.urlencode({"data": overpass_places_query(bounds)}).encode()
    request = urllib.request.Request(url, data=body, headers={"User-Agent": "civix-importer"})
    target.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(request, timeout=600) as response:
        opener = gzip.open if target.suffix == ".gz" else open
        with opener(target, "wb") as out:
            shutil.copyfileobj(response, out)


async def run(args: argparse.Namespace) -> dict[str, object]:
    bounds = Bounds(args.west, args.south, args.east, args.north)
    path: Path = args.osm_file or args.download
    if args.download:
        print(f"Downloading places in {bounds.as_dict()} from {args.overpass_url} ...", flush=True)
        download(bounds, path, args.overpass_url)
    started = time.perf_counter()
    extract = parse_places(path, (bounds.west, bounds.south, bounds.east, bounds.north))
    version = import_version_for(path, extract.osm_base)
    written = 0
    if not args.dry_run:
        from app.infrastructure.database import get_session_factory
        from app.places.importer import write_places

        async with get_session_factory()() as session:
            try:
                written = await write_places(
                    session, extract.places, import_version=version, osm_base=extract.osm_base
                )
                await session.commit()
            except BaseException:
                await session.rollback()
                print("Import failed; the previous places were left unchanged.", file=sys.stderr)
                raise
    return {
        "source": "OpenStreetMap",
        "attribution": ATTRIBUTION,
        "import_version": version,
        "osm_base": extract.osm_base.isoformat() if extract.osm_base else None,
        "source_file": path.name,
        "counts": dict(sorted(extract.counts.items())),
        "written": written,
        "dry_run": args.dry_run,
        "seconds": round(time.perf_counter() - started, 1),
    }


def main(argv: list[str] | None = None) -> None:
    print(json.dumps(asyncio.run(run(parse_args(argv))), indent=2))


if __name__ == "__main__":
    main()
