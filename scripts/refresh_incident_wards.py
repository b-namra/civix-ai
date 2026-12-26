"""Save on every incident the ward it is in now. Safe to run again at any time.

    python scripts/refresh_incident_wards.py

Uses the rule in ``civix_ward_at`` (migration 0027): the ward of the incident's
municipality that covers its point, else, in a gap between ward outlines, that
municipality's nearest ward within 300 m. ``scripts/import_boundaries.py`` runs it
after every import; run it by hand after changing wards any other way.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.boundaries.incident_wards import refresh_incident_wards  # noqa: E402
from app.infrastructure.database import dispose_engine, get_session_factory  # noqa: E402


async def run() -> int:
    try:
        async with get_session_factory()() as db:
            changed = await refresh_incident_wards(db)
            await db.commit()
    finally:
        await dispose_engine()
    print(f"incidents whose saved ward changed: {changed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run()))
