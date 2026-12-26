"""Replace the searchable places in one all-or-nothing transaction."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.places.osm_places import Place

BATCH_SIZE = 2_000

_INSERT = text(
    """
    INSERT INTO places (id, name, name_en, name_ne, kind, label, importance, search_text,
                        geom, osm_ref, import_version, osm_base)
    VALUES (:id, :name, :name_en, :name_ne, :kind, :label, :importance, :search_text,
            ST_SetSRID(ST_MakePoint(:lon, :lat), 4326), :osm_ref, :import_version, :osm_base)
    ON CONFLICT (id) DO NOTHING
    """
)


async def write_places(
    session: AsyncSession,
    places: Sequence[Place],
    *,
    import_version: str,
    osm_base: datetime | None,
) -> int:
    """Delete the old places and insert the new ones. The caller commits."""
    await session.execute(text("DELETE FROM places"))
    rows = [
        {
            "id": p.id,
            "name": p.name,
            "name_en": p.name_en,
            "name_ne": p.name_ne,
            "kind": p.kind,
            "label": p.label,
            "importance": p.importance,
            "search_text": p.search_text,
            "lon": p.lon,
            "lat": p.lat,
            "osm_ref": p.osm_ref,
            "import_version": import_version,
            "osm_base": osm_base,
        }
        for p in places
    ]
    for start in range(0, len(rows), BATCH_SIZE):
        await session.execute(_INSERT, rows[start : start + BATCH_SIZE])
    return len(rows)
