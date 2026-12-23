"""Load municipality and ward boundaries into the database.

    python scripts/import_boundaries.py boundaries.osm.gz [--municipality-level 7] [--ward-level 9]
    python scripts/import_boundaries.py wards.geojson --dry-run

See ``app/boundaries/loader.py`` for what the file must hold. The boundaries are
not stored in git: keep the file outside the repository or under ``data/``.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.boundaries.loader import (  # noqa: E402
    MUNICIPALITY_LEVEL,
    WARD_LEVEL,
    BoundaryError,
    load,
    read,
)
from app.infrastructure.database import dispose_engine, get_session_factory  # noqa: E402


async def run(path: Path, municipality_level: str, ward_level: str, dry_run: bool) -> int:
    try:
        areas = read(path, municipality_level=municipality_level, ward_level=ward_level)
    except BoundaryError as exc:
        print(f"Can't read {path.name}: {exc}")
        return 1
    municipalities = [a for a in areas if a.kind == "municipality"]
    wards = [a for a in areas if a.kind == "ward"]
    print(f"{path.name}: {len(municipalities)} municipalities, {len(wards)} wards")
    if not areas:
        print(
            "No boundaries found. The file needs boundary=administrative relations at "
            f"admin_level {municipality_level} (municipalities) and {ward_level} (wards), "
            "with their member ways and nodes."
        )
        return 1
    if dry_run:
        for area in municipalities:
            print(f"  municipality {area.name}")
        return 0
    try:
        async with get_session_factory()() as db:
            result = await load(db, areas, source_version=path.name)
            await db.commit()
    finally:
        await dispose_engine()
    print(f"municipalities added: {', '.join(result.municipalities_added) or 'none'}")
    print(f"municipalities updated: {', '.join(result.municipalities_updated) or 'none'}")
    print(f"wards added {result.wards_added}, updated {result.wards_updated}")
    if result.wards_unplaced:
        print(f"wards not inside any municipality: {', '.join(result.wards_unplaced)}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("file", type=Path)
    parser.add_argument("--municipality-level", default=MUNICIPALITY_LEVEL)
    parser.add_argument("--ward-level", default=WARD_LEVEL)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    return asyncio.run(run(args.file, args.municipality_level, args.ward_level, args.dry_run))


if __name__ == "__main__":
    raise SystemExit(main())
