"""Read searchable places from an OpenStreetMap XML extract.

Every row comes from a named OSM object in the file: areas and neighbourhoods,
junctions, hospitals and clinics, schools and colleges, police and fire
stations, landmarks, other named places, and named roads. Nothing is invented;
an object without a name is skipped.

Roads are grouped: all pieces of one named road that touch each other become
one search result, placed at the middle of its longest piece. Two separate
roads with the same name (common in Kathmandu) stay two results, so "rank
nearby higher" can pick the one close to the traveller.
"""

from __future__ import annotations

import gzip
import hashlib
import re
import unicodedata
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import IO

#: Words for the kinds of place, shown under each search result.
KIND_LABELS = {
    "area": "Area",
    "junction": "Junction",
    "hospital": "Hospital",
    "health": "Clinic",
    "school": "School",
    "emergency": "Emergency service",
    "landmark": "Landmark",
    "road": "Road",
    "place": "Place",
}

_NAME_KEYS = ("name", "name:en", "name:ne", "alt_name", "old_name", "short_name", "official_name")
_MAJOR_ROADS = {"motorway", "trunk", "primary", "secondary"}
_ROAD_TYPES = {
    "motorway",
    "trunk",
    "primary",
    "secondary",
    "tertiary",
    "unclassified",
    "residential",
    "living_street",
    "service",
    "pedestrian",
    "track",
    "road",
    "footway",
    "path",
    "steps",
    "cycleway",
}
_DEVANAGARI = re.compile(r"[\u0900-\u097F]")


@dataclass(frozen=True)
class Place:
    id: str
    name: str
    name_en: str | None
    name_ne: str | None
    kind: str
    label: str
    importance: int
    lon: float
    lat: float
    search_text: str
    osm_ref: str


@dataclass
class _Way:
    id: int
    nodes: list[int]
    tags: dict[str, str]


@dataclass
class PlacesExtract:
    places: list[Place]
    osm_base: datetime | None
    counts: dict[str, int] = field(default_factory=dict)


def is_devanagari(text: str) -> bool:
    return bool(_DEVANAGARI.search(text))


def normalise(text: str) -> str:
    """Lower case and NFC, so typed and stored names compare the same way."""
    return " ".join(unicodedata.normalize("NFC", text).lower().split())


def classify(tags: dict[str, str]) -> tuple[str, str, int] | None:
    """Return (kind, label, importance) for a named OSM object, or None to skip it."""
    place = tags.get("place")
    amenity = tags.get("amenity")
    if place in {"city", "town"}:
        return "area", "Town", 9
    if place == "square":
        return "junction", "Square", 8
    if place in {"suburb", "quarter", "neighbourhood", "village", "locality", "hamlet"}:
        return "area", place.capitalize(), 7
    if tags.get("junction") in {"yes", "roundabout", "circular"}:
        return "junction", "Junction", 8
    if tags.get("highway") in {"traffic_signals", "mini_roundabout"}:
        return "junction", "Junction", 7
    if amenity == "hospital" or tags.get("healthcare") == "hospital":
        return "hospital", "Hospital", 8
    if amenity in {"clinic", "doctors"}:
        return "health", "Clinic", 5
    if amenity == "pharmacy":
        return "health", "Pharmacy", 3
    if amenity in {"university", "college"}:
        return "school", amenity.capitalize(), 6
    if amenity in {"school", "kindergarten"}:
        return "school", "School", 5
    if amenity == "police":
        return "emergency", "Police", 6
    if amenity == "fire_station":
        return "emergency", "Fire station", 6
    if tags.get("historic") or tags.get("tourism") in {"attraction", "museum", "viewpoint", "zoo"}:
        return "landmark", "Landmark", 7
    if amenity == "place_of_worship":
        return "landmark", "Temple or place of worship", 6
    if tags.get("leisure") in {"park", "stadium", "garden"}:
        return "landmark", tags["leisure"].capitalize(), 6
    if amenity in {"bus_station", "townhall", "marketplace"} or tags.get("aeroway") == "aerodrome":
        label = {"bus_station": "Bus station", "townhall": "Municipal office"}.get(
            amenity or "", "Landmark"
        )
        return "landmark", label, 6
    if tags.get("office") == "government":
        return "landmark", "Government office", 5
    if tags.get("highway") == "bus_stop" or tags.get("public_transport") in {
        "stop_position",
        "platform",
        "station",
    }:
        return "place", "Bus stop", 4
    if amenity or tags.get("shop") or tags.get("tourism") or tags.get("office"):
        return "place", "Place", 2
    if set(tags) <= set(_NAME_KEYS) | {"source", "note", "fixme", "description", "wikidata"}:
        # A bare named point: in Kathmandu these are mostly stops and chowks.
        return "place", "Place", 3
    return None


def _names(tags: dict[str, str]) -> tuple[str, str | None, str | None, str] | None:
    """Return (display name, English, Nepali, search text) or None when unnamed."""
    raw = tags.get("name") or tags.get("name:en") or tags.get("name:ne")
    if not raw:
        return None
    raw = raw.split(";")[0].strip() or raw
    english = tags.get("name:en") or (None if is_devanagari(raw) else raw)
    nepali = tags.get("name:ne") or (raw if is_devanagari(raw) else None)
    display = english or raw
    seen: list[str] = []
    for key in _NAME_KEYS:
        for part in (tags.get(key) or "").split(";"):
            value = normalise(part)
            if value and value not in seen:
                seen.append(value)
    return display.strip(), english, nepali, " | ".join(seen)


def _open(path: Path) -> IO[bytes]:
    if path.suffix == ".gz":
        return gzip.open(path, "rb")  # type: ignore[return-value]
    return path.open("rb")


def _tags(element: ET.Element) -> dict[str, str]:
    return {child.get("k", ""): child.get("v", "") for child in element if child.tag == "tag"}


def _centroid(points: list[tuple[float, float]]) -> tuple[float, float]:
    return sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points)


def _in_box(lon: float, lat: float, box: tuple[float, float, float, float] | None) -> bool:
    return box is None or (box[0] <= lon <= box[2] and box[1] <= lat <= box[3])


def parse_places(
    source: Path | IO[bytes], box: tuple[float, float, float, float] | None = None
) -> PlacesExtract:
    """Stream an OSM XML file (optionally .gz) and return its named places and roads.

    ``box`` is (west, south, east, north); objects outside it are skipped.
    """
    handle = _open(source) if isinstance(source, Path) else source
    coords: dict[int, tuple[float, float]] = {}
    places: list[Place] = []
    named_roads: list[_Way] = []
    other_ways: list[_Way] = []
    way_nodes: dict[int, list[int]] = {}
    relations: list[tuple[int, dict[str, str], list[int]]] = []
    osm_base: datetime | None = None
    try:
        for _, element in ET.iterparse(handle, events=("end",)):
            tag = element.tag
            if tag == "node":
                node_id = int(element.get("id", "0"))
                lon, lat = float(element.get("lon", "nan")), float(element.get("lat", "nan"))
                coords[node_id] = (lon, lat)
                if len(element):
                    place = _place_from(f"n{node_id}", _tags(element), lon, lat, box)
                    if place:
                        places.append(place)
                element.clear()
            elif tag == "way":
                tags = _tags(element)
                nodes = [int(child.get("ref", "0")) for child in element if child.tag == "nd"]
                way_id = int(element.get("id", "0"))
                way_nodes[way_id] = nodes
                if tags.get("name") or tags.get("name:en") or tags.get("name:ne"):
                    way = _Way(way_id, nodes, tags)
                    if tags.get("highway") in _ROAD_TYPES and classify(tags) is None:
                        named_roads.append(way)
                    else:
                        other_ways.append(way)
                element.clear()
            elif tag == "meta" and element.get("osm_base"):
                osm_base = datetime.fromisoformat(
                    element.get("osm_base", "").replace("Z", "+00:00")
                )
            elif tag == "relation":
                tags = _tags(element)
                if (tags.get("name") or tags.get("name:en")) and tags.get("type") in {
                    "multipolygon",
                    None,
                }:
                    members = [
                        int(child.get("ref", "0"))
                        for child in element
                        if child.tag == "member"
                        and child.get("type") == "way"
                        and child.get("role", "outer") in {"outer", ""}
                    ]
                    relations.append((int(element.get("id", "0")), tags, members))
                element.clear()
    finally:
        if isinstance(source, Path):
            handle.close()
    for rel_id, tags, members in relations:
        points = [coords[n] for m in members for n in way_nodes.get(m, ()) if n in coords]
        if points:
            lon, lat = _centroid(points)
            place = _place_from(f"r{rel_id}", tags, lon, lat, box)
            if place:
                places.append(place)
    for way in other_ways:
        points = [coords[n] for n in way.nodes if n in coords]
        if points:
            lon, lat = _centroid(points)
            place = _place_from(f"w{way.id}", way.tags, lon, lat, box)
            if place:
                places.append(place)
    places.extend(_road_places(named_roads, coords, box))
    counts: dict[str, int] = {}
    for item in places:
        counts[item.kind] = counts.get(item.kind, 0) + 1
    return PlacesExtract(places=places, osm_base=osm_base, counts=counts)


def _place_from(
    osm_ref: str,
    tags: dict[str, str],
    lon: float,
    lat: float,
    box: tuple[float, float, float, float] | None,
) -> Place | None:
    names = _names(tags)
    kind = classify(tags)
    if names is None or kind is None or not _in_box(lon, lat, box):
        return None
    display, english, nepali, search = names
    return Place(
        id=osm_ref,
        name=display,
        name_en=english,
        name_ne=nepali,
        kind=kind[0],
        label=kind[1],
        importance=kind[2],
        lon=lon,
        lat=lat,
        search_text=search,
        osm_ref=osm_ref,
    )


def _road_places(
    ways: Iterable[_Way],
    coords: dict[int, tuple[float, float]],
    box: tuple[float, float, float, float] | None,
) -> list[Place]:
    """One place per connected group of pieces of the same named road."""
    by_name: dict[str, list[_Way]] = {}
    for way in ways:
        names = _names(way.tags)
        if names:
            by_name.setdefault(normalise(names[0]), []).append(way)
    result: list[Place] = []
    for group in by_name.values():
        parent = list(range(len(group)))

        def find(i: int, parent: list[int] = parent) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        owner: dict[int, int] = {}
        for index, way in enumerate(group):
            for node in (way.nodes[0], way.nodes[-1]) if way.nodes else ():
                if node in owner:
                    parent[find(index)] = find(owner[node])
                else:
                    owner[node] = index
        components: dict[int, list[_Way]] = {}
        for index, way in enumerate(group):
            components.setdefault(find(index), []).append(way)
        for parts in components.values():
            longest = max(parts, key=lambda w: len(w.nodes))
            points = [coords[n] for n in longest.nodes if n in coords]
            if not points:
                continue
            lon, lat = points[len(points) // 2]
            if not _in_box(lon, lat, box):
                continue
            names = _names(longest.tags)
            if names is None:
                continue
            display, english, nepali, search = names
            for other in parts:
                extra = _names(other.tags)
                if extra:
                    for value in extra[3].split(" | "):
                        if value not in search.split(" | "):
                            search = f"{search} | {value}"
            first = min(w.id for w in parts)
            major = any(w.tags.get("highway") in _MAJOR_ROADS for w in parts)
            digest = hashlib.sha1(f"{normalise(display)}:{first}".encode()).hexdigest()[:12]
            result.append(
                Place(
                    id=f"road-{digest}",
                    name=display,
                    name_en=english,
                    name_ne=nepali,
                    kind="road",
                    label="Main road" if major else "Road",
                    importance=8 if major else 4,
                    lon=lon,
                    lat=lat,
                    search_text=search,
                    osm_ref=f"w{first}",
                )
            )
    return result
