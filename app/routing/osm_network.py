"""Turn an OpenStreetMap XML extract into junction-to-junction road stretches.

This module is pure Python with no database or network access, so the import
script and the tests share exactly the same logic.

Vocabulary
----------
* **junction**: an OSM node where three or more road ends meet, a dead end, or
  a point where the road's routing attributes change.
* **stretch**: the road between two junctions. It has one stable ID, shared by
  both travel directions, and keeps every OSM way ID it was built from.
* **access**: for each vehicle and each direction, ``yes``, ``no`` or
  ``unknown``. It comes from OSM tags; when the tags don't settle it, the
  answer is ``unknown`` rather than a guess.
"""

from __future__ import annotations

import gzip
import hashlib
import math
import re
import xml.etree.ElementTree as ET
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import IO, Any

from app.infrastructure.config import settings
from app.routing.geometry import EARTH_RADIUS_M

ATTRIBUTION_TEXT = "© OpenStreetMap contributors (ODbL)"
MODES = ("car", "motorcycle", "foot")
YES, NO, UNKNOWN = "yes", "no", "unknown"

#: Default access (car, motorcycle, foot) per OSM highway class, following the
#: OSM worldwide access defaults. ``unknown`` marks classes whose tags alone
#: don't say whether the vehicle can use them.
HIGHWAY_DEFAULT_ACCESS: dict[str, tuple[str, str, str]] = {
    "motorway": (YES, YES, NO),
    "trunk": (YES, YES, YES),
    "primary": (YES, YES, YES),
    "secondary": (YES, YES, YES),
    "tertiary": (YES, YES, YES),
    "unclassified": (YES, YES, YES),
    "residential": (YES, YES, YES),
    "living_street": (YES, YES, YES),
    "road": (YES, YES, YES),
    "service": (YES, YES, YES),
    "track": (UNKNOWN, UNKNOWN, YES),
    "path": (NO, UNKNOWN, YES),
    "footway": (NO, NO, YES),
    "pedestrian": (NO, NO, YES),
    "steps": (NO, NO, YES),
    "cycleway": (NO, NO, UNKNOWN),
    "bridleway": (NO, NO, UNKNOWN),
}

#: Tags checked for each vehicle, most specific first.
MODE_ACCESS_TAGS: dict[str, tuple[str, ...]] = {
    "car": ("motorcar", "motor_vehicle", "vehicle", "access"),
    "motorcycle": ("motorcycle", "motor_vehicle", "vehicle", "access"),
    "foot": ("foot", "access"),
}
ALLOWED_VALUES = {"yes", "designated", "permissive", "destination", "official"}
DENIED_VALUES = {"no", "private", "military", "agricultural", "forestry", "use_sidepath"}

FACILITY_AMENITIES = {
    "hospital",
    "clinic",
    "police",
    "fire_station",
    "school",
    "college",
    "university",
}
WATERWAY_TYPES = {"river", "stream", "canal", "drain"}


# --------------------------------------------------------------------------- parsing


@dataclass
class OsmWay:
    id: int
    nodes: list[int]
    tags: dict[str, str]


@dataclass
class OsmFeature:
    """A waterway or critical facility carried along for the GIS tables."""

    kind: str  # "waterway" or "facility"
    osm_type: str  # "node" or "way"
    osm_id: int
    tags: dict[str, str]
    coords: list[tuple[float, float]]


@dataclass
class OsmExtract:
    coords: dict[int, tuple[float, float]]  # node id -> (lon, lat)
    roads: list[OsmWay]
    features: list[OsmFeature]
    osm_base: datetime | None


def _open(path: Path) -> IO[bytes]:
    if path.suffix == ".gz":
        return gzip.open(path, "rb")  # type: ignore[return-value]
    return path.open("rb")


def parse_osm_xml(source: Path | IO[bytes]) -> OsmExtract:
    """Stream an OSM XML file (optionally .gz) and keep roads, rivers and facilities."""
    handle = _open(source) if isinstance(source, Path) else source
    coords: dict[int, tuple[float, float]] = {}
    roads: list[OsmWay] = []
    feature_ways: list[OsmWay] = []
    features: list[OsmFeature] = []
    osm_base: datetime | None = None
    try:
        for _, element in ET.iterparse(handle, events=("end",)):
            tag = element.tag
            if tag == "node":
                node_id = int(element.get("id", "0"))
                lon, lat = float(element.get("lon", "nan")), float(element.get("lat", "nan"))
                coords[node_id] = (lon, lat)
                node_tags = _tags(element)
                if node_tags.get("amenity") in FACILITY_AMENITIES:
                    features.append(
                        OsmFeature("facility", "node", node_id, node_tags, [(lon, lat)])
                    )
                element.clear()
            elif tag == "way":
                way_tags = _tags(element)
                nodes = [int(child.get("ref", "0")) for child in element if child.tag == "nd"]
                way = OsmWay(int(element.get("id", "0")), nodes, way_tags)
                if is_routable(way_tags):
                    roads.append(way)
                elif (
                    way_tags.get("waterway") in WATERWAY_TYPES
                    or way_tags.get("amenity") in FACILITY_AMENITIES
                ):
                    feature_ways.append(way)
                element.clear()
            elif tag == "meta" and element.get("osm_base"):
                osm_base = datetime.fromisoformat(
                    element.get("osm_base", "").replace("Z", "+00:00")
                )
            elif tag == "relation":
                element.clear()
    finally:
        if isinstance(source, Path):
            handle.close()
    for way in feature_ways:
        points = [coords[node] for node in way.nodes if node in coords]
        if len(points) != len(way.nodes) or not points:
            continue
        kind = "waterway" if way.tags.get("waterway") in WATERWAY_TYPES else "facility"
        features.append(OsmFeature(kind, "way", way.id, way.tags, points))
    return OsmExtract(coords=coords, roads=roads, features=features, osm_base=osm_base)


def _tags(element: ET.Element) -> dict[str, str]:
    return {
        child.get("k", ""): child.get("v", "")
        for child in element
        if child.tag == "tag" and child.get("k")
    }


# ---------------------------------------------------------------------- road attributes


def base_highway(tags: dict[str, str]) -> str:
    return tags.get("highway", "").removesuffix("_link")


def is_routable(tags: dict[str, str]) -> bool:
    if tags.get("area") == "yes":
        return False
    return base_highway(tags) in HIGHWAY_DEFAULT_ACCESS


def parse_width_m(value: str | None) -> float | None:
    """Parse OSM ``width`` (metres); feet and unparseable values give ``None``."""
    if not value:
        return None
    text = value.strip().lower().replace(",", ".")
    if "'" in text or "ft" in text or '"' in text:
        return None
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(m|meter|meters|metre|metres)?", text)
    return float(match.group(1)) if match else None


def _access_value(raw: str) -> str | None:
    value = raw.split(";")[0].strip().lower()
    if value in ALLOWED_VALUES:
        return YES
    if value in DENIED_VALUES:
        return NO
    return UNKNOWN if value else None


@dataclass(frozen=True)
class AccessDecision:
    value: str
    reason: str


def mode_access(tags: dict[str, str], mode: str) -> AccessDecision:
    """Decide whether a way suits a vehicle at all (direction is handled separately)."""
    highway = base_highway(tags)
    default = HIGHWAY_DEFAULT_ACCESS[highway][MODES.index(mode)]
    order = MODE_ACCESS_TAGS[mode]
    specific = order[:2] if mode != "foot" else order[:1]
    for key in specific:
        if key in tags and (value := _access_value(tags[key])) is not None:
            return AccessDecision(value, f"{key}={tags[key]}")
    if mode == "car":
        width = parse_width_m(tags.get("width"))
        if width is not None and width < settings.routing_min_car_width_m:
            return AccessDecision(NO, f"width={tags['width']} below car minimum")
    for key in order[len(specific) :]:
        if key in tags and (value := _access_value(tags[key])) is not None:
            if value == YES and default == NO:
                # ``access=yes`` on a footway doesn't open it to cars.
                return AccessDecision(default, f"default for highway={highway}")
            return AccessDecision(value, f"{key}={tags[key]}")
    return AccessDecision(default, f"default for highway={highway}")


def _yes(value: str | None) -> bool:
    return (value or "").strip().lower() in {"yes", "true", "1"}


def oneway_direction(tags: dict[str, str], mode: str) -> int:
    """1 = only along the way, -1 = only against it, 0 = both directions."""
    if mode == "foot":
        raw = tags.get("oneway:foot")
        if raw is None and base_highway(tags) in {"footway", "pedestrian", "path", "steps"}:
            raw = tags.get("oneway")
        return _parse_oneway(raw, implied=False)
    raw = tags.get("oneway:motorcycle") if mode == "motorcycle" else None
    if raw is None:
        raw = tags.get("oneway")
    implied = tags.get("junction") in {"roundabout", "circular"} or base_highway(tags) == "motorway"
    return _parse_oneway(raw, implied=implied)


def _parse_oneway(raw: str | None, *, implied: bool) -> int:
    value = (raw or "").strip().lower()
    if value in {"yes", "true", "1"}:
        return 1
    if value in {"-1", "reverse"}:
        return -1
    if value == "no":
        return 0
    return 1 if implied else 0


def parse_speed_kph(value: str | None) -> float | None:
    if not value:
        return None
    match = re.search(r"\d+(?:\.\d+)?", value)
    if not match:
        return None
    speed = float(match.group())
    return speed * 1.60934 if "mph" in value.lower() else speed


def mode_speeds(tags: dict[str, str]) -> tuple[dict[str, float], str]:
    """Return ESTIMATED speeds per vehicle and a label saying where they came from."""
    highway = base_highway(tags)
    car_table = settings.routing_default_speeds_kph
    car = car_table.get(highway, car_table["unclassified"])
    label = f"ESTIMATE: configured default for highway={highway}"
    limit = parse_speed_kph(tags.get("maxspeed"))
    if limit is not None and limit < car:
        car = limit
        label += f", capped by OSM maxspeed={tags['maxspeed']}"
    motorcycle = min(car, settings.routing_motorcycle_speeds_kph.get(highway, car))
    if highway in {"path", "footway", "pedestrian", "cycleway", "bridleway"}:
        motorcycle = settings.routing_motorcycle_speeds_kph.get(highway, 10.0)
    foot = (
        settings.routing_steps_speed_kph if highway == "steps" else settings.routing_foot_speed_kph
    )
    return {"car": car, "motorcycle": motorcycle, "foot": foot}, label


def layer_of(tags: dict[str, str]) -> int:
    try:
        layer = int(float(tags.get("layer", "0") or 0))
    except ValueError:
        layer = 0
    if layer == 0 and _yes(tags.get("bridge")):
        return 1
    return layer


@dataclass(frozen=True)
class WayAttributes:
    """Everything routing needs about a way, oriented along its node order."""

    highway: str
    name: str | None
    bridge: bool
    tunnel: bool
    layer: int
    forward: tuple[str, str, str]  # access per MODES when travelling along the way
    backward: tuple[str, str, str]
    speeds: tuple[float, float, float]
    speed_source: str

    def reversed(self) -> WayAttributes:
        return WayAttributes(
            self.highway,
            self.name,
            self.bridge,
            self.tunnel,
            self.layer,
            self.backward,
            self.forward,
            self.speeds,
            self.speed_source,
        )


def way_attributes(tags: dict[str, str]) -> WayAttributes:
    forward: list[str] = []
    backward: list[str] = []
    for mode in MODES:
        access = mode_access(tags, mode).value
        direction = oneway_direction(tags, mode)
        forward.append(access if direction in (0, 1) else NO)
        backward.append(access if direction in (0, -1) else NO)
    speeds, label = mode_speeds(tags)
    return WayAttributes(
        highway=tags.get("highway", ""),
        name=tags.get("name") or tags.get("name:en") or tags.get("name:ne") or tags.get("ref"),
        bridge=_yes(tags.get("bridge")) or tags.get("bridge") == "covered",
        tunnel=tags.get("tunnel") not in (None, "no", "culvert"),
        layer=layer_of(tags),
        forward=(forward[0], forward[1], forward[2]),
        backward=(backward[0], backward[1], backward[2]),
        speeds=(speeds["car"], speeds["motorcycle"], speeds["foot"]),
        speed_source=label,
    )


# --------------------------------------------------------------------------- stretches


@dataclass
class Stretch:
    """One junction-to-junction piece of road, stored in canonical direction."""

    id: str
    nodes: list[int]
    coords: list[tuple[float, float]]
    length_m: float
    attributes: WayAttributes
    osm_way_ids: list[int]
    tags: dict[str, Any] = field(default_factory=dict)

    @property
    def start(self) -> int:
        return self.nodes[0]

    @property
    def end(self) -> int:
        return self.nodes[-1]


def haversine_lonlat(a: tuple[float, float], b: tuple[float, float]) -> float:
    lon1, lat1 = math.radians(a[0]), math.radians(a[1])
    lon2, lat2 = math.radians(b[0]), math.radians(b[1])
    value = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return EARTH_RADIUS_M * 2 * math.atan2(math.sqrt(value), math.sqrt(1 - value))


def polyline_length_m(coords: Iterable[tuple[float, float]]) -> float:
    points = list(coords)
    return sum(haversine_lonlat(a, b) for a, b in zip(points, points[1:], strict=False))


def stretch_id(nodes: list[int]) -> str:
    """Stable ID from the node sequence, the same whichever way it is read."""
    forward = nodes
    backward = list(reversed(nodes))
    canonical = min(forward, backward)
    digest = hashlib.sha1(",".join(map(str, canonical)).encode()).hexdigest()[:16]
    return f"st-{digest}"


@dataclass
class _Piece:
    nodes: list[int]
    attributes: WayAttributes
    way_id: int


SEMANTIC_TAGS = ("highway", "surface", "width", "galli", "service", "tracktype", "smoothness")


def build_stretches(extract: OsmExtract) -> list[Stretch]:
    """Split ways at junctions, then join pieces across plain way-to-way joins."""
    ways = sorted(extract.roads, key=lambda way: way.id)
    usage: dict[int, int] = defaultdict(int)
    clean: list[tuple[OsmWay, list[int]]] = []
    for way in ways:
        nodes = [n for i, n in enumerate(way.nodes) if i == 0 or n != way.nodes[i - 1]]
        if len(nodes) < 2 or any(node not in extract.coords for node in nodes):
            continue
        clean.append((way, nodes))
        for node in nodes:
            usage[node] += 1

    pieces: list[_Piece] = []
    tags_by_way: dict[int, dict[str, str]] = {}
    for way, nodes in clean:
        attributes = way_attributes(way.tags)
        tags_by_way[way.id] = way.tags
        current = [nodes[0]]
        for node in nodes[1:]:
            current.append(node)
            if usage[node] > 1 and node != nodes[-1]:
                pieces.append(_Piece(current, attributes, way.id))
                current = [node]
        pieces.append(_Piece(current, attributes, way.id))

    ends: dict[int, list[int]] = defaultdict(list)
    for index, piece in enumerate(pieces):
        ends[piece.nodes[0]].append(index)
        ends[piece.nodes[-1]].append(index)

    def joinable(node: int) -> bool:
        attached = ends[node]
        return len(attached) == 2 and attached[0] != attached[1]

    def other(node: int, index: int) -> int:
        first, second = ends[node]
        return second if first == index else first

    used = [False] * len(pieces)
    stretches: list[Stretch] = []
    seen_ids: set[str] = set()
    for index in range(len(pieces)):
        if used[index]:
            continue
        # Walk backwards to the head of the chain this piece belongs to.
        head_index, head_reversed = index, False
        visited = {index}
        while True:
            head = pieces[head_index]
            start_node = head.nodes[-1] if head_reversed else head.nodes[0]
            if not joinable(start_node):
                break
            prev_index = other(start_node, head_index)
            if prev_index in visited or used[prev_index]:
                break
            prev = pieces[prev_index]
            prev_reversed = prev.nodes[0] == start_node  # prev must END at start_node
            if not _compatible(prev, prev_reversed, head, head_reversed):
                break
            visited.add(prev_index)
            head_index, head_reversed = prev_index, prev_reversed
        # Walk forwards from the head, collecting compatible pieces.
        chain = [(head_index, head_reversed)]
        used[head_index] = True
        while True:
            tail_index, tail_reversed = chain[-1]
            tail = pieces[tail_index]
            end_node = tail.nodes[0] if tail_reversed else tail.nodes[-1]
            if not joinable(end_node):
                break
            next_index = other(end_node, tail_index)
            if used[next_index]:
                break
            nxt = pieces[next_index]
            next_reversed = nxt.nodes[-1] == end_node
            if not _compatible(tail, tail_reversed, nxt, next_reversed):
                break
            used[next_index] = True
            chain.append((next_index, next_reversed))
        stretches.append(_make_stretch(chain, pieces, extract.coords, tags_by_way, seen_ids))
    return stretches


def _oriented(piece: _Piece, reversed_: bool) -> WayAttributes:
    return piece.attributes.reversed() if reversed_ else piece.attributes


def _compatible(a: _Piece, a_rev: bool, b: _Piece, b_rev: bool) -> bool:
    return _oriented(a, a_rev) == _oriented(b, b_rev)


def _make_stretch(
    chain: list[tuple[int, bool]],
    pieces: list[_Piece],
    coords: dict[int, tuple[float, float]],
    tags_by_way: dict[int, dict[str, str]],
    seen_ids: set[str],
) -> Stretch:
    nodes: list[int] = []
    way_ids: list[int] = []
    for piece_index, reversed_ in chain:
        piece_nodes = pieces[piece_index].nodes
        ordered = list(reversed(piece_nodes)) if reversed_ else piece_nodes
        nodes.extend(ordered if not nodes else ordered[1:])
        if pieces[piece_index].way_id not in way_ids:
            way_ids.append(pieces[piece_index].way_id)
    attributes = _oriented(pieces[chain[0][0]], chain[0][1])
    if list(reversed(nodes)) < nodes:
        nodes = list(reversed(nodes))
        attributes = attributes.reversed()
    identifier = stretch_id(nodes)
    if identifier in seen_ids:  # an exact duplicate of another way's nodes
        identifier = f"{identifier}-w{way_ids[0]}"
    seen_ids.add(identifier)
    points = [coords[node] for node in nodes]
    source_tags = tags_by_way[way_ids[0]]
    return Stretch(
        id=identifier,
        nodes=nodes,
        coords=points,
        length_m=polyline_length_m(points),
        attributes=attributes,
        osm_way_ids=way_ids,
        tags={key: source_tags[key] for key in SEMANTIC_TAGS if key in source_tags},
    )


def iter_directions(stretch: Stretch) -> Iterator[tuple[str, bool, tuple[str, str, str]]]:
    """Yield (suffix, along_canonical, access) for each direction some vehicle may use."""
    for suffix, along, access in (
        ("f", True, stretch.attributes.forward),
        ("b", False, stretch.attributes.backward),
    ):
        if any(value != NO for value in access):
            yield suffix, along, access
