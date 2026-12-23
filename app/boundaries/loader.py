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
from sqlalchemy import select

from app.domain.core_models import Municipality, Ward

MUNICIPALITY_LEVEL = "7"
WARD_LEVEL = "9"
_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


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


def _multi(geometry: BaseGeometry) -> MultiPolygon:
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
        name = tags.get("name:en") or tags.get("name") or f"relation {relation_id}"
        areas.append(
            Area(
                kind=kind,
                name=name,
                geometry=_multi(geometry),
                ward=ward_number(tags.get("ref") or tags.get("name")) if kind == "ward" else None,
                source=f"osm:relation/{relation_id}",
                names=[
                    n for n in {tags.get("name"), tags.get("name:en"), tags.get("name:ne")} if n
                ],
            )
        )
    return areas


def read_geojson(path: Path) -> list[Area]:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as handle:
        body = json.load(handle)
    return geojson_areas(body, f"geojson:{path.name}")


def geojson_areas(body: dict[str, Any], label: str) -> list[Area]:
    """Areas from a GeoJSON FeatureCollection (``kind``, ``name``, ``code``, ...)."""
    if not isinstance(body, dict) or not isinstance(body.get("features"), list):
        raise BoundaryError("Expected a GeoJSON FeatureCollection")
    areas = []
    for index, feature in enumerate(body["features"]):
        props = feature.get("properties") or {}
        kind = str(props.get("kind", "")).lower()
        if kind not in {"municipality", "ward"}:
            raise BoundaryError(f"Feature {index}: kind must be municipality or ward")
        name = str(props.get("name") or "")
        if not name:
            raise BoundaryError(f"Feature {index}: name is required")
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
                parent=props.get("municipality"),
                source=f"{label}#{index}",
                names=[name],
            )
        )
    return areas


def read(path: str | Path, **levels: str) -> list[Area]:
    path = Path(path)
    name = path.name.lower()
    if name.endswith((".geojson", ".json", ".geojson.gz", ".json.gz")):
        return read_geojson(path)
    if name.endswith((".osm", ".osm.gz", ".xml", ".xml.gz")):
        return read_osm(path, **levels)
    raise BoundaryError("Give an .osm(.gz) or .geojson file")


def _key(text: str) -> str:
    text = text.lower()
    for word in ("metropolitan city", "sub-metropolitan city", "municipality", "rural", "city"):
        text = text.replace(word, " ")
    return re.sub(r"[^a-z0-9]+", "", text)


def _code_for(name: str) -> str:
    return re.sub(r"[^A-Z0-9]+", "-", name.upper()).strip("-")[:64]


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
    by_name = {_key(m.name): m for m in existing}
    placed: list[tuple[Municipality, MultiPolygon]] = []
    for area in (a for a in areas if a.kind == "municipality"):
        row = by_code.get((area.code or "").upper())
        if row is None:
            row = next((by_name[_key(n)] for n in area.names if _key(n) in by_name), None)
        if row is None:
            row = Municipality(
                id=uuid.uuid4(),
                code=area.code or _code_for(area.name),
                name=area.name,
                configuration={},
            )
            db.add(row)
            by_code[row.code.upper()] = row
            by_name[_key(row.name)] = row
            result.municipalities_added.append(row.code)
        else:
            result.municipalities_updated.append(row.code)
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
        ward.geometry = from_shape(area.geometry, srid=4326)
        ward.source_version = source_version[:128]
    await db.flush()
    return result
