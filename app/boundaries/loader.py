"""Load municipality and ward boundaries from OpenStreetMap or GeoJSON.

Input, either:

* **OSM XML** (``.osm`` or ``.osm.gz``) holding complete ``boundary=administrative``
  relations with their member ways and nodes, such as an Overpass answer to
  ``rel[boundary=administrative][admin_level~"^(7|9)$"](area); (._;>;); out body;``.
  In Nepal's OSM tagging a municipality (metropolitan city, sub-metropolitan city,
  municipality, rural municipality) is ``admin_level=7`` and a ward ``admin_level=9``;
  both levels can be changed.
* **GeoJSON** FeatureCollection of Polygon or MultiPolygon features with properties
  ``kind`` (``municipality`` or ``ward``), ``name``, and optionally ``code`` and, for
  a ward, ``ward`` (its number) and ``municipality`` (the municipality's code or name).
  A file converted from OSM may give ``admin_level`` (7 or 9) instead of ``kind``,
  ``parent_municipality`` instead of ``municipality``, and ``name:en``, ``name:ne``
  and ``osm_id``.

A municipality whose only name is in Nepali takes its English name from the wards
inside it that name it (``parent_municipality``). Its Nepali name is kept as
``name_ne``. A ward with no Nepali name gets "<municipality> वडा नं. <n>".

A municipality is matched to an existing row by code, then by name (``name:en``
too), so the seeded KMC, LMC and BMC rows get their boundaries; others are added
with a code made from the name. A ward belongs to the municipality its interior
point falls in (or the one its properties name), and is keyed by its number.
Running the loader again replaces the geometries; it deletes nothing.
"""

from __future__ import annotations

import gzip
import json
import re
import uuid
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from geoalchemy2.shape import from_shape
from shapely.geometry import LineString, MultiPolygon, Polygon, shape
from shapely.geometry.base import BaseGeometry
from shapely.ops import polygonize, unary_union
from shapely.validation import make_valid
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from app.domain.core_models import Municipality, User, Ward

MUNICIPALITY_LEVEL = "7"
WARD_LEVEL = "9"
_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_DEVANAGARI = str.maketrans("0123456789", "०१२३४५६७८९")
#: Characters that don't show but make two equal names differ (zero-width joiners and the like).
_INVISIBLE = dict.fromkeys(map(ord, "\u00ad\u200b\u200c\u200d\u2060\ufeff"))


class BoundaryError(ValueError):
    pass


@dataclass
class Area:
    kind: str  # "municipality" or "ward"
    name: str
    geometry: MultiPolygon
    code: str | None = None
    ward: str | None = None
    parent: str | None = None  # a ward's municipality, by code or name, if given
    source: str = ""
    names: list[str] = field(default_factory=list)
    name_ne: str | None = None


def clean(text: str | None) -> str | None:
    """The name without invisible characters and doubled spaces, or None if nothing is left."""
    if text is None:
        return None
    text = " ".join(str(text).translate(_INVISIBLE).split())
    return text or None


def _latin(text: str | None) -> bool:
    return bool(text) and bool(re.search(r"[A-Za-z]", str(text)))


def _devanagari(text: str | None) -> bool:
    return bool(text) and bool(re.search(r"[\u0900-\u097f]", str(text)))


def ward_name_ne(municipality_ne: str | None, ward: str) -> str | None:
    """ "काठमाडौँ महानगरपालिका वडा नं. ५" for a ward with no Nepali name of its own."""
    if not municipality_ne:
        return None
    return f"{municipality_ne} वडा नं. {ward.translate(_DEVANAGARI)}"


def fill_english_names(areas: list[Area]) -> None:
    """Give a municipality named only in Nepali the English name its wards use for it."""
    wards = [a for a in areas if a.kind == "ward" and _latin(a.parent)]
    for area in (a for a in areas if a.kind == "municipality" and not _latin(a.name)):
        counts: dict[str, int] = {}
        for ward in wards:
            if area.geometry.covers(ward.geometry.representative_point()):
                counts[str(ward.parent)] = counts.get(str(ward.parent), 0) + 1
        if counts:
            english = max(counts, key=lambda name: counts[name])
            if area.name not in area.names:
                area.names.append(area.name)
            area.name = english
            area.names.append(english)


def _multi(geometry: BaseGeometry) -> MultiPolygon:
    """A MultiPolygon, repaired if the outline crosses itself: an invalid boundary in
    the database makes the point-in-ward checks fail for every report near it."""
    if not geometry.is_valid:
        geometry = make_valid(geometry)
    if isinstance(geometry, Polygon):
        return MultiPolygon([geometry])
    if isinstance(geometry, MultiPolygon):
        return geometry
    polygons = [g for g in getattr(geometry, "geoms", []) if isinstance(g, Polygon)]
    if not polygons:
        raise BoundaryError("No polygon in the geometry")
    return MultiPolygon(polygons)


def ward_number(text: str | None) -> str | None:
    """The ward number in a ref or name such as "5", "Ward No. 5", "Kathmandu-05", "वडा नं. ५"."""
    if not text:
        return None
    found = re.findall(r"\d+", text.translate(_DIGITS))
    return str(int(found[-1])) if found else None


def read_osm(
    path: Path, municipality_level: str = MUNICIPALITY_LEVEL, ward_level: str = WARD_LEVEL
) -> list[Area]:
    """Assemble each administrative relation's member ways into polygons."""
    opener = gzip.open if path.suffix == ".gz" else open
    nodes: dict[str, tuple[float, float]] = {}
    ways: dict[str, list[str]] = {}
    relations: list[tuple[str, dict[str, str], list[tuple[str, str]]]] = []
    with opener(path, "rb") as handle:
        for _, element in ET.iterparse(handle, events=("end",)):
            if element.tag == "node":
                nodes[element.get("id", "")] = (
                    float(element.get("lon", "0")),
                    float(element.get("lat", "0")),
                )
            elif element.tag == "way":
                ways[element.get("id", "")] = [n.get("ref", "") for n in element.findall("nd")]
            elif element.tag == "relation":
                tags = {t.get("k", ""): t.get("v", "") for t in element.findall("tag")}
                if tags.get("boundary") == "administrative" and tags.get("admin_level") in {
                    municipality_level,
                    ward_level,
                }:
                    members = [
                        (m.get("ref", ""), m.get("role", "") or "outer")
                        for m in element.findall("member")
                        if m.get("type") == "way"
                    ]
                    relations.append((element.get("id", ""), tags, members))
            if element.tag in {"node", "way", "relation"}:
                element.clear()
    areas = []
    for relation_id, tags, members in relations:
        lines: dict[str, list[LineString]] = {"outer": [], "inner": []}
        missing = 0
        for way_id, role in members:
            refs = ways.get(way_id)
            if not refs or any(r not in nodes for r in refs):
                missing += 1
                continue
            if len(refs) >= 2:
                lines["inner" if role == "inner" else "outer"].append(
                    LineString([nodes[r] for r in refs])
                )
        outer = list(polygonize(lines["outer"]))
        if not outer:
            raise BoundaryError(
                f"Relation {relation_id} ({tags.get('name')}) has no closed outline"
                + (f": {missing} member ways are missing from the file" if missing else "")
            )
        geometry = unary_union(outer)
        inner = list(polygonize(lines["inner"]))
        if inner:
            geometry = geometry.difference(unary_union(inner))
        kind = "ward" if tags.get("admin_level") == ward_level else "municipality"
        name = clean(tags.get("name:en")) or clean(tags.get("name")) or f"relation {relation_id}"
        name_ne = clean(tags.get("name:ne")) or (
            clean(tags.get("name")) if _devanagari(tags.get("name")) else None
        )
        areas.append(
            Area(
                kind=kind,
                name=name,
                geometry=_multi(geometry),
                ward=ward_number(tags.get("ref") or tags.get("name")) if kind == "ward" else None,
                source=f"osm:relation/{relation_id}",
                names=[
                    n
                    for n in {
                        clean(tags.get("name")),
                        clean(tags.get("name:en")),
                        clean(tags.get("name:ne")),
                    }
                    if n
                ],
                name_ne=name_ne,
            )
        )
    fill_english_names(areas)
    return areas


def read_geojson(
    path: Path, municipality_level: str = MUNICIPALITY_LEVEL, ward_level: str = WARD_LEVEL
) -> list[Area]:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as handle:
        body = json.load(handle)
    return geojson_areas(
        body, f"geojson:{path.name}", municipality_level=municipality_level, ward_level=ward_level
    )


def _kind(props: dict[str, Any], municipality_level: str, ward_level: str) -> str:
    kind = str(props.get("kind") or "").lower()
    if not kind and props.get("admin_level") is not None:
        level = str(props["admin_level"])
        kind = {municipality_level: "municipality", ward_level: "ward"}.get(level, "")
    return kind


def geojson_areas(
    body: dict[str, Any],
    label: str,
    *,
    municipality_level: str = MUNICIPALITY_LEVEL,
    ward_level: str = WARD_LEVEL,
) -> list[Area]:
    """Areas from a GeoJSON FeatureCollection (``kind`` or ``admin_level``, ``name``, ...)."""
    if not isinstance(body, dict) or not isinstance(body.get("features"), list):
        raise BoundaryError("Expected a GeoJSON FeatureCollection")
    areas = []
    for index, feature in enumerate(body["features"]):
        props = feature.get("properties") or {}
        kind = _kind(props, municipality_level, ward_level)
        if kind not in {"municipality", "ward"}:
            raise BoundaryError(
                f"Feature {index}: kind must be municipality or ward "
                f"(or admin_level {municipality_level} or {ward_level})"
            )
        name = clean(props.get("name:en")) or clean(props.get("name")) or ""
        if not name:
            raise BoundaryError(f"Feature {index}: name is required")
        name_ne = clean(props.get("name:ne")) or (
            clean(props.get("name")) if _devanagari(props.get("name")) else None
        )
        try:
            geometry = _multi(shape(feature["geometry"]))
        except Exception as exc:  # noqa: BLE001 - any bad shape is the caller's error
            raise BoundaryError(f"Feature {index}: not a polygon ({exc})") from exc
        areas.append(
            Area(
                kind=kind,
                name=name,
                geometry=geometry,
                code=props.get("code"),
                ward=ward_number(str(props.get("ward") or props.get("code") or name))
                if kind == "ward"
                else None,
                parent=clean(props.get("municipality") or props.get("parent_municipality")),
                source=f"osm:relation/{props['osm_id']}"
                if props.get("osm_id")
                else f"{label}#{index}",
                names=[
                    n
                    for n in dict.fromkeys(
                        [name, clean(props.get("name")), clean(props.get("name:ne"))]
                    )
                    if n
                ],
                name_ne=name_ne,
            )
        )
    fill_english_names(areas)
    return areas


def read(path: str | Path, **levels: str) -> list[Area]:
    path = Path(path)
    name = path.name.lower()
    if name.endswith((".geojson", ".json", ".geojson.gz", ".json.gz")):
        return read_geojson(path, **levels)
    if name.endswith((".osm", ".osm.gz", ".xml", ".xml.gz")):
        return read_osm(path, **levels)
    raise BoundaryError("Give an .osm(.gz) or .geojson file")


def _osm_id(area: Area) -> int | None:
    if area.source.startswith("osm:relation/"):
        try:
            return int(area.source.rsplit("/", 1)[1])
        except ValueError:
            return None
    return None


def read_rules(path: str | Path | None) -> dict[str, Any]:
    """A corrections or service-area file (JSON), or {} when there is none."""
    if path is None:
        return {}
    path = Path(path)
    if not path.exists():
        return {}
    body = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(body, dict) or not isinstance(body.get("municipalities"), list):
        raise BoundaryError(f"{path.name}: expected an object with a municipalities list")
    return body


def apply_corrections(areas: list[Area], corrections: dict[str, Any]) -> list[str]:
    """Fix municipality names by OSM relation id; returns what was changed."""
    fixes = {
        int(item["osm_id"]): item
        for item in corrections.get("municipalities", [])
        if isinstance(item, dict) and item.get("osm_id") is not None
    }
    done = []
    for area in areas:
        fix = fixes.get(_osm_id(area) or -1) if area.kind == "municipality" else None
        if fix is None:
            continue
        if fix.get("name_ne"):
            wrong = area.name_ne
            area.name_ne = clean(fix["name_ne"])
            area.names = [n for n in area.names if n != wrong]
            if area.name_ne and area.name_ne not in area.names:
                area.names.append(area.name_ne)
            done.append(f"{area.name}: name_ne {wrong} -> {area.name_ne}")
        if fix.get("name") and _latin(fix["name"]):
            area.name = str(clean(fix["name"]))
            if area.name not in area.names:
                area.names.append(area.name)
    return done


def keep_service_area(
    areas: list[Area], service_area: dict[str, Any]
) -> tuple[list[Area], list[str]]:
    """Only the listed municipalities (by OSM relation id) and the wards inside them.

    Returns the areas kept and the names of the municipalities left out."""
    wanted = {
        int(item["osm_id"])
        for item in service_area.get("municipalities", [])
        if isinstance(item, dict) and item.get("osm_id") is not None
    }
    if not wanted:
        return areas, []
    kept = [a for a in areas if a.kind == "municipality" and _osm_id(a) in wanted]
    dropped = [a.name for a in areas if a.kind == "municipality" and _osm_id(a) not in wanted]
    names = {_key(n) for a in kept for n in [a.name, *a.names] if _key(n)}
    for ward in (a for a in areas if a.kind == "ward"):
        point = ward.geometry.representative_point()
        by_name = ward.parent is not None and _key(str(ward.parent)) in names
        if by_name or any(m.geometry.covers(point) for m in kept):
            kept.append(ward)
    return kept, dropped


def _key(text: str) -> str:
    """A name to match on: English without "municipality" and the like, or the Nepali as is."""
    text = clean(text) or ""
    latin = text.lower()
    for word in ("metropolitan city", "sub-metropolitan city", "municipality", "rural", "city"):
        latin = latin.replace(word, " ")
    latin = re.sub(r"[^a-z0-9]+", "", latin)
    return latin or text


def _code_for(name: str) -> str:
    """ "Chandragiri Municipality" -> "CHANDRAGIRI"; Nepali-only names give ""."""
    text = re.sub(
        r"\b(sub-metropolitan city|metropolitan city|rural municipality|municipality)\b",
        " ",
        name,
        flags=re.IGNORECASE,
    )
    return re.sub(r"[^A-Z0-9]+", "-", text.upper()).strip("-")[:64]


async def unload_outside(db: Any, keep_codes: set[str]) -> tuple[list[str], list[str]]:
    """Remove every other municipality that has a boundary: its wards always go, and
    the row too unless users, incidents, observations or road updates still refer to
    it, in which case only its boundary is cleared (so nothing is placed there).
    Returns (removed codes, cleared codes). The caller commits."""
    removed, cleared = [], []
    others = (
        await db.execute(
            select(Municipality).where(
                Municipality.boundary.is_not(None), Municipality.code.not_in(sorted(keep_codes))
            )
        )
    ).scalars()
    for row in list(others.all()):
        await db.execute(delete(Ward).where(Ward.municipality_id == row.id))
        # Users would silently lose their municipality (the key is ON DELETE SET NULL).
        has_users = await db.scalar(select(User.id).where(User.municipality_id == row.id).limit(1))
        if has_users is not None:
            row.boundary = None
            cleared.append(row.code)
            continue
        try:
            async with db.begin_nested():
                await db.delete(row)
                await db.flush()
            removed.append(row.code)
        except IntegrityError:
            row.boundary = None
            cleared.append(row.code)
    await db.flush()
    return removed, cleared


@dataclass
class LoadResult:
    municipalities_added: list[str] = field(default_factory=list)
    municipalities_updated: list[str] = field(default_factory=list)
    wards_added: int = 0
    wards_updated: int = 0
    wards_unplaced: list[str] = field(default_factory=list)


async def load(db: Any, areas: Iterable[Area], *, source_version: str) -> LoadResult:
    """Write the areas into ``municipalities`` and ``wards``. The caller commits."""
    areas = list(areas)
    result = LoadResult()
    existing = list((await db.execute(select(Municipality))).scalars().all())
    by_code = {m.code.upper(): m for m in existing}
    by_name = {_key(m.name): m for m in existing if _key(m.name)}
    by_name.update({_key(m.name_ne): m for m in existing if m.name_ne and _key(m.name_ne)})
    placed: list[tuple[Municipality, MultiPolygon]] = []
    for area in (a for a in areas if a.kind == "municipality"):
        row = by_code.get((area.code or "").upper())
        if row is None:
            row = next(
                (by_name[_key(n)] for n in area.names if _key(n) and _key(n) in by_name), None
            )
        if row is None:
            row = Municipality(
                id=uuid.uuid4(),
                code=area.code or _code_for(area.name) or _code_for(area.source),
                name=area.name,
                configuration={},
            )
            db.add(row)
            by_code[row.code.upper()] = row
            by_name[_key(row.name)] = row
            result.municipalities_added.append(row.code)
        else:
            result.municipalities_updated.append(row.code)
        if area.name_ne:
            row.name_ne = area.name_ne[:255]
            by_name.setdefault(_key(area.name_ne), row)
        row.boundary = from_shape(area.geometry, srid=4326)
        placed.append((row, area.geometry))
    await db.flush()
    for area in (a for a in areas if a.kind == "ward"):
        parent = None
        if area.parent:
            parent = by_code.get(str(area.parent).upper()) or by_name.get(_key(str(area.parent)))
        if parent is None:
            point = area.geometry.representative_point()
            parent = next((m for m, g in placed if g.covers(point)), None)
        if parent is None:  # a municipality loaded in an earlier run
            parent = (
                await db.execute(
                    select(Municipality)
                    .where(
                        func.ST_Covers(Municipality.boundary, func.ST_GeomFromText(point.wkt, 4326))
                    )
                    .order_by(func.ST_Area(Municipality.boundary))
                    .limit(1)
                )
            ).scalar_one_or_none()
        if parent is None or not area.ward:
            result.wards_unplaced.append(area.name)
            continue
        ward = (
            (
                await db.execute(
                    select(Ward).where(Ward.municipality_id == parent.id, Ward.code == area.ward)
                )
            )
            .scalars()
            .first()
        )
        if ward is None:
            ward = Ward(id=uuid.uuid4(), municipality_id=parent.id, code=area.ward)
            db.add(ward)
            result.wards_added += 1
        else:
            result.wards_updated += 1
        ward.name = area.name
        ward.name_ne = (area.name_ne or ward_name_ne(parent.name_ne, area.ward) or "")[:255] or None
        ward.geometry = from_shape(area.geometry, srid=4326)
        ward.source_version = source_version[:128]
    await db.flush()
    return result
