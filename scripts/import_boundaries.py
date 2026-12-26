"""Load municipality and ward boundaries into the database.

    python scripts/import_boundaries.py boundaries.osm.gz [--municipality-level 7] [--ward-level 9]
    python scripts/import_boundaries.py wards.geojson --dry-run
    python scripts/import_boundaries.py municipalities.geojson wards.geojson

Give the municipality and ward files in one run: a municipality named only in Nepali
takes its English name (and code) from its wards, and wards are placed in it.

Beside the first file, ``corrections.json`` (name fixes by OSM relation id) and
``service_area.json`` (the municipalities to serve) are applied when present; give
``--corrections`` or ``--service-area`` to use other files, or ``none`` to skip one.
With a service area, every other municipality boundary in the database is unloaded.

See ``app/boundaries/loader.py`` for what the file must hold. The boundaries are
not stored in git: keep the file outside the repository or under ``data/``.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.boundaries.incident_wards import refresh_incident_wards  # noqa: E402
from app.boundaries.loader import (  # noqa: E402
    MUNICIPALITY_LEVEL,
    WARD_LEVEL,
    BoundaryError,
    apply_corrections,
    fill_english_names,
    keep_service_area,
    load,
    read,
    read_rules,
    unload_outside,
)
from app.infrastructure.database import dispose_engine, get_session_factory  # noqa: E402


def _rules_path(given: str | None, paths: list[Path], name: str) -> Path | None:
    if given == "none":
        return None
    return Path(given) if given else paths[0].parent / name


async def run(
    paths: list[Path],
    municipality_level: str,
    ward_level: str,
    dry_run: bool,
    corrections: Path | None = None,
    service_area: Path | None = None,
) -> int:
    areas = []
    for path in paths:
        try:
            areas += read(path, municipality_level=municipality_level, ward_level=ward_level)
        except BoundaryError as exc:
            print(f"Can't read {path.name}: {exc}")
            return 1
    fill_english_names(areas)
    try:
        fixes, served = read_rules(corrections), read_rules(service_area)
    except (BoundaryError, ValueError) as exc:
        print(f"Can't read the rules: {exc}")
        return 1
    for change in apply_corrections(areas, fixes):
        print(f"corrected {change}")
    areas, left_out = keep_service_area(areas, served)
    if left_out:
        print(f"outside the service area, not loaded: {', '.join(sorted(left_out))}")
    municipalities = [a for a in areas if a.kind == "municipality"]
    wards = [a for a in areas if a.kind == "ward"]
    label = " + ".join(p.name for p in paths)
    print(f"{label}: {len(municipalities)} municipalities, {len(wards)} wards")
    if not areas:
        print(
            "No boundaries found. The file needs boundary=administrative relations at "
            f"admin_level {municipality_level} (municipalities) and {ward_level} (wards), "
            "with their member ways and nodes."
        )
        return 1
    if dry_run:
        for area in municipalities:
            print(f"  municipality {area.name} ({area.name_ne or '-'})")
        return 0
    try:
        async with get_session_factory()() as db:
            result = await load(db, areas, source_version=label)
            removed: list[str] = []
            cleared: list[str] = []
            if served:
                keep = set(result.municipalities_added + result.municipalities_updated)
                removed, cleared = await unload_outside(db, keep)
            # New or changed ward outlines: save each incident's ward again.
            moved = await refresh_incident_wards(db)
            await db.commit()
    finally:
        await dispose_engine()
    print(f"municipalities added: {', '.join(result.municipalities_added) or 'none'}")
    print(f"municipalities updated: {', '.join(result.municipalities_updated) or 'none'}")
    print(f"wards added {result.wards_added}, updated {result.wards_updated}")
    print(f"incidents whose saved ward changed: {moved}")
    if removed:
        print(f"unloaded (outside the service area): {', '.join(removed)}")
    if cleared:
        print(f"boundary cleared but kept, still in use: {', '.join(cleared)}")
    if result.wards_unplaced:
        print(f"wards not inside any municipality: {', '.join(result.wards_unplaced)}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("files", type=Path, nargs="+")
    parser.add_argument("--municipality-level", default=MUNICIPALITY_LEVEL)
    parser.add_argument("--ward-level", default=WARD_LEVEL)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--corrections", help="name fixes (default: corrections.json beside)")
    parser.add_argument("--service-area", help="municipalities served (service_area.json)")
    args = parser.parse_args()
    return asyncio.run(
        run(
            args.files,
            args.municipality_level,
            args.ward_level,
            args.dry_run,
            corrections=_rules_path(args.corrections, args.files, "corrections.json"),
            service_area=_rules_path(args.service_area, args.files, "service_area.json"),
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
