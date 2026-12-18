"""Typo-tolerant place search with PostgreSQL trigrams, nearby results first.

How a result is scored:

* ``word_similarity`` between what was typed and the closest run of words in
  the stored names (English, Nepali and other names). This is what forgives
  spelling mistakes: "koteswor" still finds "Koteshwor".
* a bonus when a name starts with what was typed, a smaller one when it only
  contains it, so typing "thap" puts "Thapathali" first;
* a small bonus for important kinds (towns, junctions, hospitals, main roads);
* when the traveller's position is known, a bonus that fades with distance
  (half of it is gone at about 3.5 km), so of two roads with the same name the
  near one comes first.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.places.osm_places import normalise

#: Lowest word similarity that still counts as a match. pg_trgm's default is 0.6,
#: which misses common Romanised spelling variants of Nepali place names.
MATCH_THRESHOLD = 0.3
MAX_QUERY_LENGTH = 80


@dataclass(frozen=True)
class PlaceHit:
    id: str
    name: str
    name_en: str | None
    name_ne: str | None
    kind: str
    label: str
    lat: float
    lon: float
    distance_m: float | None
    score: float


def _like_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


_SEARCH_SQL = text(
    """
    WITH scored AS (
        SELECT p.id, p.name, p.name_en, p.name_ne, p.kind, p.label,
               ST_Y(p.geom) AS lat, ST_X(p.geom) AS lon,
               CASE WHEN CAST(:lat AS double precision) IS NULL THEN NULL
                    ELSE ST_Distance(
                        p.geom::geography,
                        ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography)
               END AS distance_m,
               word_similarity(:q, p.search_text) AS ws,
               (p.search_text LIKE :prefix ESCAPE '\\'
                    OR p.search_text LIKE :word_prefix ESCAPE '\\') AS starts,
               p.search_text LIKE :contains ESCAPE '\\' AS has,
               p.importance
        FROM places p
        WHERE p.search_text LIKE :contains ESCAPE '\\'
           OR (char_length(:q) >= 3 AND :q <% p.search_text)
    )
    SELECT *,
           ws
           + CASE WHEN starts THEN 0.45 WHEN has THEN 0.2 ELSE 0 END
           + importance * 0.02
           + CASE WHEN distance_m IS NULL THEN 0 ELSE 0.35 * exp(-distance_m / 5000.0) END
             AS score
    FROM scored
    ORDER BY score DESC, distance_m NULLS LAST, name
    LIMIT :limit
    """
)


async def search_places(
    db: AsyncSession,
    query: str,
    *,
    near: tuple[float, float] | None = None,
    limit: int = 8,
) -> list[PlaceHit]:
    """Search names. ``near`` is (lat, lon) of the traveller, if known."""
    q = normalise(query)[:MAX_QUERY_LENGTH]
    if not q:
        return []
    escaped = _like_escape(q)
    await db.execute(
        text("SELECT set_config('pg_trgm.word_similarity_threshold', :t, true)"),
        {"t": str(MATCH_THRESHOLD)},
    )
    params: dict[str, Any] = {
        "q": q,
        "prefix": f"{escaped}%",
        "word_prefix": f"% {escaped}%",
        "contains": f"%{escaped}%",
        "lat": near[0] if near else None,
        "lon": near[1] if near else None,
        "limit": max(1, min(limit, 20)) * 3,
    }
    rows = (await db.execute(_SEARCH_SQL, params)).mappings().all()
    # The same name and kind more than once (pieces of "Ring Road", or a school
    # mapped twice) shows only the best-placed one: the nearest when we know where
    # the traveller is.
    seen: set[tuple[str, str]] = set()
    unique = []
    for row in rows:
        key = (normalise(row["name"]), row["label"])
        if key not in seen:
            seen.add(key)
            unique.append(row)
    rows = unique[: params["limit"] // 3]
    return [
        PlaceHit(
            id=row["id"],
            name=row["name"],
            name_en=row["name_en"],
            name_ne=row["name_ne"],
            kind=row["kind"],
            label=row["label"],
            lat=float(row["lat"]),
            lon=float(row["lon"]),
            distance_m=None if row["distance_m"] is None else float(row["distance_m"]),
            score=float(row["score"]),
        )
        for row in rows
    ]


_NEAREST_SQL = text(
    """
    SELECT p.id, p.name, p.name_en, p.name_ne, p.kind, p.label,
           ST_Y(p.geom) AS lat, ST_X(p.geom) AS lon,
           ST_Distance(p.geom::geography,
                       ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography) AS distance_m
    FROM places p
    WHERE p.kind <> 'road'
    ORDER BY p.geom <-> ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)
    LIMIT 1
    """
)


async def nearest_place(
    db: AsyncSession, lat: float, lon: float, *, within_m: float = 250.0
) -> PlaceHit | None:
    """The closest named place (not a road) to a point, if one is near enough."""
    row = (await db.execute(_NEAREST_SQL, {"lat": lat, "lon": lon})).mappings().first()
    if row is None or float(row["distance_m"]) > within_m:
        return None
    return PlaceHit(
        id=row["id"],
        name=row["name"],
        name_en=row["name_en"],
        name_ne=row["name_ne"],
        kind=row["kind"],
        label=row["label"],
        lat=float(row["lat"]),
        lon=float(row["lon"]),
        distance_m=float(row["distance_m"]),
        score=0.0,
    )


async def place_count(db: AsyncSession) -> tuple[int, str | None, Any]:
    row = (
        (
            await db.execute(
                text(
                    "SELECT count(*) AS n, max(import_version) AS version, max(osm_base) AS base "
                    "FROM places"
                )
            )
        )
        .mappings()
        .one()
    )
    return int(row["n"]), row["version"], row["base"]
