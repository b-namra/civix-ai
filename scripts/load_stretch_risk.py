"""Load the passability risk table (road_stretch_risk) from a CSV or JSON file.

The app never runs a model. Whoever builds the risk numbers writes a file with
these columns and this script replaces the whole table with it, in one
transaction:

    road_stretch_id,risk,confidence,assessed
    st-0a1b2c3d4e5f6a7b,0.82,0.7,2026-07-14T06:00:00+05:45

``risk`` and ``confidence`` are between 0 and 1, and ``assessed`` needs a time
zone. Every problem in the file is listed at once and nothing is loaded if
there is one.

    uv run python scripts/load_stretch_risk.py --file risk.csv --dry-run
    uv run python scripts/load_stretch_risk.py --file risk.csv --check-network

Instead of the table, the server can read the file directly: set
``STRETCH_RISK_FILE=/path/to/risk.csv``.
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from app.evidence.risk_table import RiskTableError, StretchRisk, parse_file, replace_table
from app.infrastructure.database import get_session_factory


async def unknown_stretches(rows: list[StretchRisk]) -> list[str]:
    from app.routing.service import get_routing_service

    network = await get_routing_service().network()
    return [row.road_stretch_id for row in rows if not network.segment_exists(row.road_stretch_id)]


async def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--file", required=True, help="a .csv or .json file")
    parser.add_argument("--dry-run", action="store_true", help="check the file, load nothing")
    parser.add_argument(
        "--check-network",
        action="store_true",
        help="also list stretch IDs that aren't in the imported road network",
    )
    args = parser.parse_args(argv)
    try:
        rows = parse_file(args.file)
    except RiskTableError as exc:
        print(f"Not loaded. {exc}", file=sys.stderr)
        return 2
    print(f"{len(rows)} rows read from {args.file}.")
    if args.check_network:
        unknown = await unknown_stretches(rows)
        if unknown:
            print(f"{len(unknown)} stretch IDs aren't in the road network, e.g. {unknown[:5]}")
    if args.dry_run:
        print("Dry run: nothing loaded.")
        return 0
    async with get_session_factory()() as db:
        count = await replace_table(db, rows)
    print(f"road_stretch_risk now has {count} rows.")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
