"""In-memory road network with A* search, mid-road snapping and closure handling.

How a route is found
--------------------
1. **Snap.** Each clicked point is matched to the nearest point on an actual road
   line (not the nearest junction) that the chosen vehicle may use, through a
   uniform grid index of road segments.
2. **Virtual links.** From the snapped origin, the search may leave along the
   road towards whichever end the road's direction allows, paying only for the
   part of the road actually driven. The destination is reached the same way.
3. **A\\*.** The search expands junctions in order of ``cost so far + estimate
   of cost to go``. The estimate is the straight-line distance to the
   destination divided by the fastest speed any road allows this vehicle, so it
   can never overestimate. That keeps A* exact (the same answer as Dijkstra)
   while exploring far fewer junctions.
4. **Time-aware conditions.** The search keeps, for every junction, the
   estimated time the traveller gets there. Before using a road it asks
   :class:`~app.routing.conditions.RoadConditions` about that road *at that
   time*, for that vehicle: closed (skip it), slower (multiply its time) or
   normal. A closure therefore only matters to trips that reach it while it
   is in force.
5. **Overlaps.** A full closure also removes other stretches that genuinely
   overlap it: at least ``routing_overlap_min_length_m`` of them lies within
   ``routing_overlap_tolerance_m`` of the closed line, on the same level
   (same bridge flag and OSM layer), not counting the area within
   ``routing_overlap_junction_clearance_m`` of the closed stretch's ends.
   Roads that merely meet the closed one at a junction stay usable.
"""

from __future__ import annotations

import heapq
import math
import time
import uuid
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.application.dates import MONTHS, clock_12h
from app.domain.enums import RoutingMode, Vehicle
from app.infrastructure.config import settings
from app.routing.conditions import (
    OPEN,
    RoadConditions,
    StretchCondition,
    StretchEffect,
    effects_from_evidence,
)
from app.routing.evidence import condition_multiplier, influences_routing
from app.routing.types import (
    CalculatedRoute,
    EvidenceRecord,
    RouteExplanation,
    RoutePoint,
    TopologyEdge,
    TopologyNode,
)

EARTH_RADIUS_M = 6_371_000.0
DEG_M = math.pi / 180 * EARTH_RADIUS_M  # metres per degree of latitude
GRID_CELL_M = 250.0
#: Shortest part of a road that can be selected, metres.
MIN_SELECTION_M = 1.0
VEHICLES = (Vehicle.CAR, Vehicle.MOTORCYCLE, Vehicle.FOOT)
ACCESS_NO, ACCESS_YES, ACCESS_UNKNOWN = 0, 1, 2
_ACCESS_CODE = {"no": ACCESS_NO, "yes": ACCESS_YES, "unknown": ACCESS_UNKNOWN}
VEHICLE_LABEL = {Vehicle.CAR: "cars", Vehicle.MOTORCYCLE: "motorbikes", Vehicle.FOOT: "walking"}


class RoutingError(ValueError):
    """A stable routing failure surfaced by the application API."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.details: dict[str, Any] = details or {}


CAUSE_TEXT = {
    "CITIZEN_REPORTS": "reports from people on the road",
    "CONSTRUCTION": "construction",
    "WATERLOGGING": "waterlogging",
    "FLOOD": "flooding",
    "FALLEN_TREE": "a fallen tree",
    "ACCIDENT": "an accident",
    "LANDSLIDE": "a landslide",
    "EVENT": "an event",
    "OTHER": "other reasons",
}


def local_time(value: datetime) -> str:
    """Kathmandu wall-clock time for messages, e.g. ``5:30 PM on 18 Dec``."""
    local = value.astimezone(ZoneInfo(settings.display_timezone))
    return f"{clock_12h(local)} on {local.day} {MONTHS[local.month - 1]}"


def describe_effect(effect: StretchEffect, vehicle: Vehicle | None = None) -> str:
    """Plain words for an effect: ``closed for construction until 5:30 PM on 18 Dec``."""
    if effect.kind == "SLOW":
        what = f"slow ({effect.time_factor:g}x the usual time)"
    elif effect.kind == "ONE_WAY":
        what = "one-way in the other direction"
    elif effect.kind == "VEHICLE_RESTRICTION" and vehicle is not None:
        what = f"closed to {VEHICLE_LABEL[vehicle]}"
    else:
        what = "closed"
    if effect.cause:
        what += f" because of {CAUSE_TEXT.get(effect.cause, effect.cause.lower())}"
    if effect.ends_at is not None:
        what += f" until about {local_time(effect.ends_at)}"
    return what


def effect_details(effect: StretchEffect | None, road: str | None) -> dict[str, Any]:
    if effect is None:
        return {"road": road}
    return {
        "road": road or effect.road_name,
        "kind": effect.kind,
        "cause": effect.cause,
        "source": effect.source.value,
        "update_id": effect.update_id,
        "starts_at": effect.starts_at.isoformat(),
        "expected_end_at": effect.ends_at.isoformat() if effect.ends_at else None,
    }


@dataclass
class EdgeInput:
    """One travel direction of a stretch, as read from PostGIS or a fixture."""

    id: str
    physical_segment_id: str
    from_node: str
    to_node: str
    coords: list[tuple[float, float]]  # (lon, lat) in travel direction
    length_m: float
    name: str | None
    highway_class: str
    speed_source: str
    access: tuple[str, str, str]  # car, motorcycle, foot
    speeds_kph: tuple[float, float, float]
    layer: int = 0
    bridge: bool = False
    one_way: bool = False
    flood_risk: dict[str, float] | None = None
    provenance: dict[str, Any] = field(default_factory=dict)
    osm_way_ids: tuple[int, ...] = ()


@dataclass
class _Stretch:
    id: str
    coords: list[tuple[float, float]]  # canonical direction
    cum_m: list[float]  # distance from coords[0] to each vertex, metres
    start: int
    end: int
    layer: int
    bridge: bool
    forward: int = -1  # edge index travelling coords[0] -> coords[-1]
    backward: int = -1  # edge index travelling coords[-1] -> coords[0]

    @property
    def length_m(self) -> float:
        return self.cum_m[-1]


@dataclass(frozen=True)
class Snap:
    stretch: int
    offset_m: float  # distance from the stretch's canonical start
    point: RoutePoint
    distance_m: float


@dataclass(frozen=True)
class NetworkInfo:
    source: str  # "OpenStreetMap" or "SIMULATED_DEMO"
    import_version: str | None = None
    osm_base: datetime | None = None
    imported_at: datetime | None = None
    attribution: str = "© OpenStreetMap contributors"


def _seg_len(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lat2 = math.radians(a[1]), math.radians(b[1])
    value = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin(math.radians(b[0] - a[0]) / 2) ** 2
    )
    return EARTH_RADIUS_M * 2 * math.atan2(math.sqrt(value), math.sqrt(1 - value))


def _point_segment(
    px: float, py: float, ax: float, ay: float, bx: float, by: float
) -> tuple[float, float]:
    """Distance from P to segment AB and the fraction t of the closest point."""
    dx, dy = bx - ax, by - ay
    length_sq = dx * dx + dy * dy
    t = 0.0 if length_sq == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length_sq))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy)), t


class RoadNetwork:
    """Compact routable graph: integer node and edge indices, per-vehicle costs."""

    def __init__(
        self,
        nodes: dict[str, tuple[float, float]],
        edges: Sequence[EdgeInput],
        info: NetworkInfo,
    ) -> None:
        self.info = info
        self.node_ids: list[str] = []
        self.node_lonlat: list[tuple[float, float]] = []
        self._node_index: dict[str, int] = {}
        for node_id, lonlat in nodes.items():
            self._node_index[node_id] = len(self.node_ids)
            self.node_ids.append(node_id)
            self.node_lonlat.append(lonlat)

        self.stretches: list[_Stretch] = []
        self.stretch_index: dict[str, int] = {}
        self.edges: list[EdgeInput] = []
        self.e_from: list[int] = []
        self.e_to: list[int] = []
        self.e_stretch: list[int] = []
        self.e_along: list[bool] = []
        self.e_access: dict[Vehicle, list[int]] = {v: [] for v in VEHICLES}
        self.e_seconds: dict[Vehicle, list[float]] = {v: [] for v in VEHICLES}
        self.outgoing: list[list[int]] = [[] for _ in self.node_ids]
        for edge in edges:
            self._add_edge(edge)

        lats = [lat for _, lat in self.node_lonlat] or [27.7]
        self.ref_lat = (min(lats) + max(lats)) / 2
        self.cos_ref = math.cos(math.radians(self.ref_lat))
        self.cell_lat = GRID_CELL_M / DEG_M
        self.cell_lon = GRID_CELL_M / (DEG_M * self.cos_ref)
        self.grid: dict[tuple[int, int], list[tuple[int, int]]] = defaultdict(list)
        for index, stretch in enumerate(self.stretches):
            for seg in range(len(stretch.coords) - 1):
                (x1, y1), (x2, y2) = stretch.coords[seg], stretch.coords[seg + 1]
                for cx in range(self._cx(min(x1, x2)), self._cx(max(x1, x2)) + 1):
                    for cy in range(self._cy(min(y1, y2)), self._cy(max(y1, y2)) + 1):
                        self.grid[(cx, cy)].append((index, seg))

        self._main_component: dict[Vehicle, set[int]] = {}
        self._overlap_cache: dict[int, set[int]] = {}
        self.edge_id_index = {edge.id: index for index, edge in enumerate(self.edges)}
        self._usable_nodes: dict[Vehicle, int] = {}
        self.max_speed_mps: dict[Vehicle, float] = {}
        for vehicle in VEHICLES:
            speeds = [
                self.edges[i].length_m / seconds
                for i, seconds in enumerate(self.e_seconds[vehicle])
                if seconds > 0 and math.isfinite(seconds)
            ]
            self.max_speed_mps[vehicle] = max(speeds, default=1.0)

    # ------------------------------------------------------------------ building

    def _node(self, node_id: str) -> int:
        try:
            return self._node_index[node_id]
        except KeyError as exc:
            raise ValueError(f"edge refers to unknown node {node_id}") from exc

    def _add_edge(self, edge: EdgeInput) -> None:
        if len(edge.coords) < 2:
            return
        index = len(self.edges)
        source, target = self._node(edge.from_node), self._node(edge.to_node)
        stretch_idx = self.stretch_index.get(edge.physical_segment_id)
        if stretch_idx is None:
            coords = list(edge.coords)
            cum = [0.0]
            for a, b in zip(coords, coords[1:], strict=False):
                cum.append(cum[-1] + _seg_len(a, b))
            stretch_idx = len(self.stretches)
            self.stretch_index[edge.physical_segment_id] = stretch_idx
            self.stretches.append(
                _Stretch(
                    id=edge.physical_segment_id,
                    coords=coords,
                    cum_m=cum,
                    start=source,
                    end=target,
                    layer=edge.layer,
                    bridge=edge.bridge,
                )
            )
        stretch = self.stretches[stretch_idx]
        along = list(edge.coords) == stretch.coords
        if not along and list(reversed(edge.coords)) != stretch.coords:
            raise ValueError(f"edge {edge.id} does not follow stretch {stretch.id}")
        if along and stretch.forward == -1:
            stretch.forward = index
        elif not along and stretch.backward == -1:
            stretch.backward = index
        else:
            return  # duplicate direction; keep the first
        self.edges.append(edge)
        self.e_from.append(source)
        self.e_to.append(target)
        self.e_stretch.append(stretch_idx)
        self.e_along.append(along)
        for position, vehicle in enumerate(VEHICLES):
            code = _ACCESS_CODE.get(edge.access[position], ACCESS_UNKNOWN)
            speed = edge.speeds_kph[position]
            self.e_access[vehicle].append(code)
            self.e_seconds[vehicle].append(
                math.inf if code == ACCESS_NO or speed <= 0 else edge.length_m / (speed / 3.6)
            )
        self.outgoing[source].append(index)

    @classmethod
    def from_topology(
        cls,
        nodes: Iterable[TopologyNode],
        edges: Iterable[TopologyEdge],
        info: NetworkInfo | None = None,
    ) -> RoadNetwork:
        node_map = {node.id: (node.point.longitude, node.point.latitude) for node in nodes}
        inputs = [
            EdgeInput(
                id=edge.id,
                physical_segment_id=edge.physical_segment_id,
                from_node=edge.from_node,
                to_node=edge.to_node,
                coords=[(p.longitude, p.latitude) for p in edge.geometry],
                length_m=edge.length_m,
                name=edge.name,
                highway_class=edge.highway_class,
                speed_source=edge.speed_source,
                access=(
                    edge.access.get(Vehicle.CAR, "yes"),
                    edge.access.get(Vehicle.MOTORCYCLE, "yes"),
                    edge.access.get(Vehicle.FOOT, "yes"),
                ),
                speeds_kph=(
                    edge.vehicle_speeds_kph.get(Vehicle.CAR, edge.speed_kph),
                    edge.vehicle_speeds_kph.get(Vehicle.MOTORCYCLE, edge.speed_kph),
                    edge.vehicle_speeds_kph.get(Vehicle.FOOT, settings.routing_foot_speed_kph),
                ),
                layer=edge.layer,
                bridge=edge.bridge,
                one_way=edge.one_way,
                flood_risk=edge.flood_risk or None,
                provenance=edge.provenance,
                osm_way_ids=edge.osm_way_ids,
            )
            for edge in edges
        ]
        return cls(node_map, inputs, info or NetworkInfo(source="SIMULATED_DEMO"))

    # ------------------------------------------------------------------ geometry

    def _cx(self, lon: float) -> int:
        return math.floor(lon / self.cell_lon)

    def _cy(self, lat: float) -> int:
        return math.floor(lat / self.cell_lat)

    def _xy(self, lonlat: tuple[float, float]) -> tuple[float, float]:
        return lonlat[0] * DEG_M * self.cos_ref, lonlat[1] * DEG_M

    def _position(self, stretch: _Stretch, offset_m: float) -> RoutePoint:
        offset_m = max(0.0, min(offset_m, stretch.length_m))
        for seg in range(len(stretch.coords) - 1):
            if stretch.cum_m[seg + 1] >= offset_m or seg == len(stretch.coords) - 2:
                seg_len = stretch.cum_m[seg + 1] - stretch.cum_m[seg]
                t = 0.0 if seg_len == 0 else (offset_m - stretch.cum_m[seg]) / seg_len
                (x1, y1), (x2, y2) = stretch.coords[seg], stretch.coords[seg + 1]
                return RoutePoint(latitude=y1 + t * (y2 - y1), longitude=x1 + t * (x2 - x1))
        lon, lat = stretch.coords[-1]
        return RoutePoint(latitude=lat, longitude=lon)

    def _slice(self, stretch: _Stretch, start_m: float, end_m: float) -> list[RoutePoint]:
        """Points along the stretch between two offsets, in the order given."""
        low, high = sorted((start_m, end_m))
        points = [self._position(stretch, low)]
        for seg in range(1, len(stretch.coords) - 1):
            if low < stretch.cum_m[seg] < high:
                lon, lat = stretch.coords[seg]
                points.append(RoutePoint(latitude=lat, longitude=lon))
        points.append(self._position(stretch, high))
        return points if start_m <= end_m else list(reversed(points))

    def usable(self, stretch: int, vehicle: Vehicle, blocked: set[int]) -> bool:
        if stretch in blocked:
            return False
        item = self.stretches[stretch]
        return any(
            edge >= 0 and self.e_access[vehicle][edge] != ACCESS_NO
            for edge in (item.forward, item.backward)
        )

    def snap(self, point: RoutePoint, vehicle: Vehicle, blocked: set[int]) -> Snap:
        """Nearest point on a road line usable by the vehicle.

        Roads joined to the main network come first, so a click beside a short
        piece of road that connects to nothing (common in OSM) doesn't strand
        the trip. Isolated pieces are used only when nothing else is in range.
        """
        main = self.main_component(vehicle)
        if len(main) < 0.5 * self._usable_nodes[vehicle]:
            # No dominant network (tiny test graphs): plain nearest road.
            return self._snap(point, vehicle, blocked, None)
        try:
            return self._snap(point, vehicle, blocked, main)
        except RoutingError:
            return self._snap(point, vehicle, blocked, None)

    def _snap(
        self, point: RoutePoint, vehicle: Vehicle, blocked: set[int], main: set[int] | None
    ) -> Snap:
        max_m = settings.routing_max_snap_distance_m
        px, py = self._xy((point.longitude, point.latitude))
        cx, cy = self._cx(point.longitude), self._cy(point.latitude)
        best: tuple[float, int, int, float] | None = None
        seen: set[tuple[int, int]] = set()
        ring = 0
        while True:
            for dx in range(-ring, ring + 1):
                for dy in range(-ring, ring + 1):
                    if max(abs(dx), abs(dy)) != ring:
                        continue
                    for stretch_idx, seg in self.grid.get((cx + dx, cy + dy), ()):
                        if (stretch_idx, seg) in seen:
                            continue
                        seen.add((stretch_idx, seg))
                        if not self.usable(stretch_idx, vehicle, blocked):
                            continue
                        stretch = self.stretches[stretch_idx]
                        if (
                            main is not None
                            and stretch.start not in main
                            and stretch.end not in main
                        ):
                            continue
                        ax, ay = self._xy(stretch.coords[seg])
                        bx, by = self._xy(stretch.coords[seg + 1])
                        distance, t = _point_segment(px, py, ax, ay, bx, by)
                        if best is None or distance < best[0]:
                            best = (distance, stretch_idx, seg, t)
            # Everything not yet examined is at least ``ring`` cells away.
            if best is not None and best[0] <= ring * GRID_CELL_M:
                break
            if ring * GRID_CELL_M > max_m:
                break
            ring += 1
        if best is None or best[0] > max_m:
            raise RoutingError(
                "SNAP_DISTANCE_EXCEEDED",
                f"No road usable by {VEHICLE_LABEL[vehicle]} within {max_m:.0f} m of that point.",
            )
        distance, stretch_idx, seg, t = best
        stretch = self.stretches[stretch_idx]
        offset = stretch.cum_m[seg] + t * (stretch.cum_m[seg + 1] - stretch.cum_m[seg])
        return Snap(stretch_idx, offset, self._position(stretch, offset), distance)

    # ------------------------------------------------------------------ closures

    def overlapping(self, closed: int) -> set[int]:
        """Other stretches that genuinely lie on top of a closed stretch."""
        tolerance = settings.routing_overlap_tolerance_m
        min_length = settings.routing_overlap_min_length_m
        clearance = settings.routing_overlap_junction_clearance_m
        target = self.stretches[closed]
        line = [self._xy(c) for c in target.coords]
        ends = (line[0], line[-1])
        candidates: set[int] = set()
        pad_lon = tolerance / (DEG_M * self.cos_ref)
        pad_lat = tolerance / DEG_M
        for (x1, y1), (x2, y2) in zip(target.coords, target.coords[1:], strict=False):
            for cx in range(self._cx(min(x1, x2) - pad_lon), self._cx(max(x1, x2) + pad_lon) + 1):
                for cy in range(
                    self._cy(min(y1, y2) - pad_lat), self._cy(max(y1, y2) + pad_lat) + 1
                ):
                    candidates.update(index for index, _ in self.grid.get((cx, cy), ()))
        candidates.discard(closed)
        result: set[int] = set()
        for index in candidates:
            other = self.stretches[index]
            if other.layer != target.layer or other.bridge != target.bridge:
                continue
            overlap = 0.0
            points = [self._xy(c) for c in other.coords]
            for (ax, ay), (bx, by) in zip(points, points[1:], strict=False):
                seg_len = math.hypot(bx - ax, by - ay)
                steps = max(1, math.ceil(seg_len / 1.0))
                step_len = seg_len / steps
                for k in range(steps):
                    sx = ax + (bx - ax) * (k + 0.5) / steps
                    sy = ay + (by - ay) * (k + 0.5) / steps
                    if min(math.hypot(sx - ex, sy - ey) for ex, ey in ends) < clearance:
                        continue
                    near = min(
                        _point_segment(sx, sy, *line[i], *line[i + 1])[0]
                        for i in range(len(line) - 1)
                    )
                    if near <= tolerance:
                        overlap += step_len
                if overlap >= min_length:
                    result.add(index)
                    break
        return result

    def overlapping_cached(self, closed: int) -> set[int]:
        cached = self._overlap_cache.get(closed)
        if cached is None:
            cached = self.overlapping(closed)
            self._overlap_cache[closed] = cached
        return cached

    def conditions_for(
        self, evidence: Sequence[EvidenceRecord], now: datetime | None = None
    ) -> RoadConditions:
        """Conditions from verified road evidence alone (no official updates)."""
        return RoadConditions(self, effects_from_evidence(evidence, now))

    def stretch_open(
        self,
        stretch: int,
        at: float,
        vehicle: Vehicle,
        conditions: RoadConditions,
        offset_m: float | None = None,
    ) -> StretchCondition:
        """Open if at least one direction usable by the vehicle is passable at ``at``.

        With ``offset_m`` (a point on the stretch), a closure of only another part of the
        stretch does not count."""
        within = None if offset_m is None else (offset_m, offset_m)
        item = self.stretches[stretch]
        decision: StretchCondition | None = None
        for edge in (item.forward, item.backward):
            if edge < 0 or not math.isfinite(self.e_seconds[vehicle][edge]):
                continue
            state = conditions.edge_condition(edge, at, vehicle, within)
            if state.passable:
                return state
            decision = decision or state
        return decision or StretchCondition(passable=False)

    # ------------------------------------------------------------------ search

    def route(
        self,
        origin: RoutePoint,
        destination: RoutePoint,
        *,
        vehicle: Vehicle,
        mode: RoutingMode,
        frame: str = "NOW",
        evidence: Sequence[EvidenceRecord] = (),
        conditions: RoadConditions | None = None,
        depart_at: datetime | None = None,
        suggest_wait: bool = True,
    ) -> CalculatedRoute:
        """Fastest (or safest) route, judging every road at the time it is reached.

        ``conditions`` holds official updates and verified evidence; when it is
        not given, it is built from ``evidence``. A road is checked at the
        moment the traveller would enter it, so a closure that starts in two
        hours doesn't block a trip that passes in ten minutes.
        """
        started = time.perf_counter()
        now = datetime.now(tz=UTC)
        depart_at = depart_at or now
        board = conditions if conditions is not None else self.conditions_for(evidence, now)
        depart = depart_at.timestamp()
        start = self._snap_endpoint(origin, vehicle, depart, board, "ORIGIN")
        goal = self._snap_endpoint(destination, vehicle, depart, board, "DESTINATION")

        unknown_factor = settings.routing_unknown_access_cost_factor
        multipliers: dict[int, float] = {}
        if mode == RoutingMode.SAFEST:
            for record in evidence:
                index = self.stretch_index.get(record.physical_segment_id)
                if (
                    index is not None
                    and index not in multipliers
                    and influences_routing(record, now)
                ):
                    multipliers[index] = condition_multiplier(
                        list(evidence), record.physical_segment_id, now
                    )
        try:
            legs, expanded = self._search(
                start, goal, vehicle, mode, frame, board, depart, multipliers, unknown_factor
            )
        except RoutingError as error:
            if error.code == "NO_SAFE_ROUTE" and suggest_wait:
                self._suggest_wait(error, origin, destination, vehicle, mode, frame, board, depart)
            raise
        return self._build_route(
            legs,
            origin=origin,
            destination=destination,
            start=start,
            goal=goal,
            vehicle=vehicle,
            mode=mode,
            frame=frame,
            now=now,
            depart_at=depart_at,
            board=board,
            started=started,
            expanded=expanded,
        )

    def _snap_endpoint(
        self,
        point: RoutePoint,
        vehicle: Vehicle,
        at: float,
        board: RoadConditions,
        role: str,
    ) -> Snap:
        """Snap without moving the point off a closed road.

        If the nearest road is closed, an open road at practically the same
        spot (for example another road at the same junction) is used instead.
        Otherwise the request fails and says which road is closed, so the
        point is never moved silently to somewhere the traveller didn't pick.
        """
        snap = self.snap(point, vehicle, set())
        state = self.stretch_open(snap.stretch, at, vehicle, board, snap.offset_m)
        if state.passable:
            return snap
        closed = {
            index
            for index in self._stretches_near(point, snap.distance_m + 3.0)
            if not self.stretch_open(index, at, vehicle, board).passable
        }
        try:
            alternative = self.snap(point, vehicle, closed)
            if alternative.distance_m <= snap.distance_m + 3.0:
                return alternative
        except RoutingError:
            pass
        raise self._closed_endpoint_error(role, snap.stretch, state, vehicle, arriving=False)

    def _stretches_near(self, point: RoutePoint, radius_m: float) -> set[int]:
        px, py = self._xy((point.longitude, point.latitude))
        found: set[int] = set()
        reach = max(1, math.ceil(radius_m / GRID_CELL_M))
        cx, cy = self._cx(point.longitude), self._cy(point.latitude)
        for dx in range(-reach, reach + 1):
            for dy in range(-reach, reach + 1):
                for index, seg in self.grid.get((cx + dx, cy + dy), ()):
                    stretch = self.stretches[index]
                    ax, ay = self._xy(stretch.coords[seg])
                    bx, by = self._xy(stretch.coords[seg + 1])
                    if _point_segment(px, py, ax, ay, bx, by)[0] <= radius_m:
                        found.add(index)
        return found

    def _closed_endpoint_error(
        self,
        role: str,
        stretch: int,
        state: StretchCondition,
        vehicle: Vehicle,
        *,
        arriving: bool,
    ) -> RoutingError:
        road = self.road_name(stretch)
        effect = state.effect
        what = "starting point" if role == "ORIGIN" else "destination"
        when = " by the time you get there" if arriving else ""
        reason = describe_effect(effect, vehicle) if effect else "closed"
        message = (
            f"Your {what} is on {road}, which is {reason}{when}. "
            f"Pick a {what} on an open road"
            + (" or try later." if effect and effect.ends_at else ".")
        )
        return RoutingError(
            f"{role}_ON_CLOSED_ROAD",
            message,
            details=effect_details(effect, road)
            | {"segment_id": self.stretches[stretch].id, "via_overlap": state.via_overlap},
        )

    def _search(
        self,
        start: Snap,
        goal: Snap,
        vehicle: Vehicle,
        mode: RoutingMode,
        frame: str,
        board: RoadConditions,
        depart: float,
        multipliers: dict[int, float],
        unknown_factor: float,
    ) -> tuple[list[tuple[int, float, float]], int]:
        seconds = self.e_seconds[vehicle]
        access = self.e_access[vehicle]
        refused: dict[int, StretchEffect] = {}

        def state(
            edge: int, offset: float, within: tuple[float, float] | None = None
        ) -> StretchCondition:
            if not board.has_rules(edge):
                return OPEN
            result = board.edge_condition(edge, depart + offset, vehicle, within)
            if not result.passable and result.effect is not None:
                refused[id(result.effect)] = result.effect
            return result

        def travel(edge: int, fraction: float, factor: float) -> float:
            return seconds[edge] * fraction * factor

        def cost(edge: int, fraction: float, factor: float) -> float:
            value = travel(edge, fraction, factor)
            if access[edge] == ACCESS_UNKNOWN:
                value *= unknown_factor
            value *= multipliers.get(self.e_stretch[edge], 1.0)
            flood = self.edges[edge].flood_risk
            if mode == RoutingMode.SAFEST and flood:
                value *= 1.0 + max(0.0, min(1.0, flood.get(frame, 0.0))) * 4.0
            return value

        s = self.stretches[start.stretch]
        g_stretch = self.stretches[goal.stretch]
        best_total = math.inf
        best_plan: tuple[str, Any] | None = None

        # Same stretch: drive straight along it.
        if start.stretch == goal.stretch and s.length_m:
            for edge, ok in (
                (s.forward, goal.offset_m >= start.offset_m),
                (s.backward, goal.offset_m <= start.offset_m),
            ):
                if edge >= 0 and ok and math.isfinite(seconds[edge]):
                    here = state(
                        edge,
                        0.0,
                        (min(start.offset_m, goal.offset_m), max(start.offset_m, goal.offset_m)),
                    )
                    if not here.passable:
                        continue
                    fraction = abs(goal.offset_m - start.offset_m) / s.length_m
                    value = cost(edge, fraction, here.time_factor)
                    if value < best_total:
                        best_total, best_plan = value, ("direct", edge)

        # Virtual links from the snapped origin to the ends of its stretch.
        g: dict[int, float] = {}
        arrival: dict[int, float] = {}  # node -> seconds after departure
        previous: dict[int, int] = {}  # node -> edge used to reach it (-1: from origin)
        first_edge: dict[int, int] = {}
        heap: list[tuple[float, float, int]] = []
        factor = (
            0.98 * min(1.0, min(multipliers.values(), default=1.0)) / self.max_speed_mps[vehicle]
        )
        gx, gy = self._xy((goal.point.longitude, goal.point.latitude))
        node_xy = self.node_lonlat

        def heuristic(node: int) -> float:
            lon, lat = node_xy[node]
            return math.hypot(lon * DEG_M * self.cos_ref - gx, lat * DEG_M - gy) * factor

        if s.length_m:
            for edge, node, fraction in (
                (s.forward, s.end, 1 - start.offset_m / s.length_m),
                (s.backward, s.start, start.offset_m / s.length_m),
            ):
                if edge < 0 or not math.isfinite(seconds[edge]):
                    continue
                here = state(
                    edge,
                    0.0,
                    (start.offset_m, s.length_m) if node == s.end else (0.0, start.offset_m),
                )
                if not here.passable:
                    continue
                value = cost(edge, fraction, here.time_factor)
                if value < g.get(node, math.inf):
                    g[node] = value
                    arrival[node] = travel(edge, fraction, here.time_factor)
                    previous[node] = -1
                    first_edge[node] = edge
                    heapq.heappush(heap, (value + heuristic(node), value, node))

        # Virtual links from the ends of the goal stretch to the snapped goal.
        sinks: dict[int, list[tuple[int, float]]] = defaultdict(list)
        if g_stretch.length_m:
            for edge, node, fraction in (
                (g_stretch.forward, g_stretch.start, goal.offset_m / g_stretch.length_m),
                (g_stretch.backward, g_stretch.end, 1 - goal.offset_m / g_stretch.length_m),
            ):
                if edge >= 0 and math.isfinite(seconds[edge]):
                    sinks[node].append((edge, fraction))
        sink_choice: dict[int, int] = {}
        sink_blocked: StretchCondition | None = None

        settled: set[int] = set()
        best_sink: int | None = None
        expanded = 0
        while heap:
            f, value, node = heapq.heappop(heap)
            if f >= best_total:
                break
            if node in settled or value > g.get(node, math.inf):
                continue
            settled.add(node)
            expanded += 1
            at = arrival[node]
            for edge, fraction in sinks.get(node, ()):
                here = state(
                    edge,
                    at,
                    (0.0, goal.offset_m)
                    if node == g_stretch.start
                    else (goal.offset_m, g_stretch.length_m),
                )
                if not here.passable:
                    sink_blocked = sink_blocked or here
                    continue
                total = value + cost(edge, fraction, here.time_factor)
                if total < best_total:
                    best_total = total
                    best_sink = node
                    sink_choice[node] = edge
                    best_plan = ("graph", node)
            for edge in self.outgoing[node]:
                if not math.isfinite(seconds[edge]):
                    continue
                here = state(edge, at)
                if not here.passable:
                    continue
                target = self.e_to[edge]
                candidate = value + cost(edge, 1.0, here.time_factor)
                if candidate < g.get(target, math.inf):
                    g[target] = candidate
                    arrival[target] = at + travel(edge, 1.0, here.time_factor)
                    previous[target] = edge
                    heapq.heappush(heap, (candidate + heuristic(target), candidate, target))

        if best_plan is None:
            if sink_blocked is not None:
                raise self._closed_endpoint_error(
                    "DESTINATION", goal.stretch, sink_blocked, vehicle, arriving=True
                )
            if refused:
                effects = list(refused.values())
                roads = sorted({e.road_name or "a closed road" for e in effects})
                raise RoutingError(
                    "NO_SAFE_ROUTE",
                    "No open route right now: every way there is cut by a closure on "
                    + ", ".join(roads[:3])
                    + (" and others" if len(roads) > 3 else "")
                    + ".",
                    details={
                        "blocking": [effect_details(e, e.road_name) for e in effects[:10]],
                        "_effects": effects,
                    },
                )
            raise RoutingError(
                "NO_ROUTE",
                f"These two points aren't connected by roads usable by {VEHICLE_LABEL[vehicle]}.",
            )

        legs: list[tuple[int, float, float]] = []  # (edge, from offset, to offset)
        if best_plan[0] == "direct":
            legs.append((best_plan[1], start.offset_m, goal.offset_m))
        else:
            assert best_sink is not None
            chain: list[int] = []
            cursor = best_sink
            while previous[cursor] != -1:
                chain.append(previous[cursor])
                cursor = self.e_from[previous[cursor]]
            chain.reverse()
            edge = first_edge[cursor]
            legs.append((edge, start.offset_m, s.length_m if self.e_along[edge] else 0.0))
            for item in chain:
                stretch = self.stretches[self.e_stretch[item]]
                legs.append(
                    (item, 0.0, stretch.length_m)
                    if self.e_along[item]
                    else (item, stretch.length_m, 0.0)
                )
            sink_edge = sink_choice[best_sink]
            legs.append(
                (sink_edge, 0.0 if self.e_along[sink_edge] else g_stretch.length_m, goal.offset_m)
            )
        return legs, expanded

    def _suggest_wait(
        self,
        error: RoutingError,
        origin: RoutePoint,
        destination: RoutePoint,
        vehicle: Vehicle,
        mode: RoutingMode,
        frame: str,
        board: RoadConditions,
        depart: float,
    ) -> None:
        """Add the earliest departure (when a blocking closure ends) that has a route."""
        effects = error.details.pop("_effects", [])
        candidates = board.blocking_ends_after(depart, effects)
        for candidate in candidates[:6]:
            try:
                later = self.route(
                    origin,
                    destination,
                    vehicle=vehicle,
                    mode=mode,
                    frame=frame,
                    conditions=board,
                    depart_at=datetime.fromtimestamp(candidate + 1, tz=UTC),
                    suggest_wait=False,
                )
            except RoutingError:
                continue
            opens_at = later.depart_at or datetime.fromtimestamp(candidate + 1, tz=UTC)
            error.details["retry_after"] = opens_at.isoformat()
            error.details["retry_duration_seconds"] = later.duration_seconds
            error.args = (
                f"{error.args[0]} A route opens at {local_time(opens_at)}"
                " when a closure is expected to end, so waiting may help.",
            )
            return
        error.args = (f"{error.args[0]} No end time is known yet, so check again later.",)

    # ------------------------------------------------------------------ selection

    def snap_any(self, point: RoutePoint) -> Snap:
        """Nearest road of any kind (used when officials pick roads on the map)."""
        found: list[Snap] = []
        for vehicle in VEHICLES:
            try:
                found.append(self._snap(point, vehicle, set(), None))
            except RoutingError:
                continue
        if not found:
            raise RoutingError(
                "SNAP_DISTANCE_EXCEEDED",
                f"No mapped road within {settings.routing_max_snap_distance_m:.0f} m.",
            )
        return min(found, key=lambda snap: snap.distance_m)

    def path_between(
        self, a: RoutePoint, b: RoutePoint, max_m: float = 8_000.0
    ) -> list[tuple[int, bool]]:
        """Whole stretches along the shortest road path between two clicks.

        Direction of travel is ignored (an official may close a one-way road
        "against" its flow) and footpaths count three times their length, so
        the path keeps to the road the official clicked on. Each item is
        ``(stretch, forward)`` where ``forward`` is the click-to-click direction.
        """
        sa, sb = self.snap_any(a), self.snap_any(b)
        if sa.stretch == sb.stretch:
            return [(sa.stretch, sb.offset_m >= sa.offset_m)]
        if not hasattr(self, "_undirected"):
            graph: dict[int, list[tuple[int, int, bool, float]]] = defaultdict(list)
            for index, item in enumerate(self.stretches):
                roads = [e for e in (item.forward, item.backward) if e >= 0]
                motor = any(
                    self.e_access[v][e] != ACCESS_NO
                    for e in roads
                    for v in (Vehicle.CAR, Vehicle.MOTORCYCLE)
                )
                weight = item.length_m * (1.0 if motor else 3.0)
                graph[item.start].append((index, item.end, True, weight))
                graph[item.end].append((index, item.start, False, weight))
            self._undirected = graph
        first, last = self.stretches[sa.stretch], self.stretches[sb.stretch]
        dist: dict[int, float] = {first.end: 0.0, first.start: 0.0}
        came: dict[int, tuple[int, int, bool] | None] = {first.end: None, first.start: None}
        start_dir = {first.end: True, first.start: False}
        heap = [(0.0, first.end), (0.0, first.start)]
        goals = {last.start: True, last.end: False}  # node -> direction along last stretch
        reached: int | None = None
        while heap:
            d, node = heapq.heappop(heap)
            if d > dist.get(node, math.inf) or d > max_m * 3:
                continue
            if node in goals:
                reached = node
                break
            for stretch, other, forward, weight in self._undirected.get(node, ()):
                if stretch in (sa.stretch, sb.stretch):
                    continue
                candidate = d + weight
                if candidate < dist.get(other, math.inf):
                    dist[other] = candidate
                    came[other] = (node, stretch, forward)
                    heapq.heappush(heap, (candidate, other))
        if reached is None:
            raise RoutingError(
                "NO_ROUTE", "Those two points aren't joined by mapped roads close together."
            )
        chain: list[tuple[int, bool]] = []
        cursor = reached
        while came[cursor] is not None:
            node, stretch, forward = came[cursor]  # type: ignore[misc]
            chain.append((stretch, forward))
            cursor = node
        chain.reverse()
        return [(sa.stretch, start_dir[cursor]), *chain, (sb.stretch, goals[reached])]

    # ------------------------------------------------------------------ partial selection

    def _undirected_graph(self) -> dict[int, list[tuple[int, int, bool, float]]]:
        if not hasattr(self, "_undirected"):
            graph: dict[int, list[tuple[int, int, bool, float]]] = defaultdict(list)
            for index, item in enumerate(self.stretches):
                roads = [e for e in (item.forward, item.backward) if e >= 0]
                motor = any(
                    self.e_access[v][e] != ACCESS_NO
                    for e in roads
                    for v in (Vehicle.CAR, Vehicle.MOTORCYCLE)
                )
                weight = item.length_m * (1.0 if motor else 3.0)
                graph[item.start].append((index, item.end, True, weight))
                graph[item.end].append((index, item.start, False, weight))
            self._undirected = graph
        return self._undirected

    def _paths_between(
        self, sa: Snap, sb: Snap, wanted: int = 3, max_m: float = 8_000.0
    ) -> list[list[tuple[int, bool]]]:
        """Up to ``wanted`` different stretch chains joining two snapped points.

        Each chain is ``(stretch, travelling_start_to_end)`` from the first stretch to
        the last, both included. The first is the shortest; later ones avoid the roads
        of the earlier ones where they can, so staff can pick between real alternatives.
        """
        graph = self._undirected_graph()
        first, last = self.stretches[sa.stretch], self.stretches[sb.stretch]
        starts = {first.start: sa.offset_m, first.end: first.length_m - sa.offset_m}
        goals = {last.start: sb.offset_m, last.end: last.length_m - sb.offset_m}
        found: list[list[tuple[int, bool]]] = []
        lengths: list[float] = []
        penalty: dict[int, float] = {}
        for _ in range(wanted * 2):
            dist: dict[int, float] = {}
            came: dict[int, tuple[int, int, bool] | None] = {}
            heap: list[tuple[float, int, bool]] = []
            for node, cost in starts.items():
                if cost < dist.get(node, math.inf):
                    dist[node] = cost
                    came[node] = None
                    heapq.heappush(heap, (cost, node, False))
            reached: int | None = None
            while heap:
                d, node, is_goal = heapq.heappop(heap)
                if is_goal:
                    reached = node
                    break
                if d > dist.get(node, math.inf) or d > max_m * 3:
                    continue
                if node in goals:
                    heapq.heappush(heap, (d + goals[node], node, True))
                for stretch, other, forward, weight in graph.get(node, ()):
                    if stretch in (sa.stretch, sb.stretch):
                        continue
                    candidate = d + weight * penalty.get(stretch, 1.0)
                    if candidate < dist.get(other, math.inf):
                        dist[other] = candidate
                        came[other] = (node, stretch, forward)
                        heapq.heappush(heap, (candidate, other, False))
            if reached is None:
                break
            chain: list[tuple[int, bool]] = []
            cursor = reached
            while came[cursor] is not None:
                node, stretch, forward = came[cursor]  # type: ignore[misc]
                chain.append((stretch, forward))
                cursor = node
            chain.reverse()
            full = [(sa.stretch, cursor == first.end), *chain, (sb.stretch, reached == last.start)]
            # first stretch: leaving by its END node means travelling start->end
            key = tuple(item[0] for item in full)
            if all(tuple(item[0] for item in other) != key for other in found):
                length = sum(self.stretches[i].length_m for i, _ in chain)
                if not found or length <= 4 * lengths[0] + 400.0:
                    found.append(full)
                    lengths.append(length)
            for stretch, _forward in chain:
                penalty[stretch] = penalty.get(stretch, 1.0) * 6.0
            if not chain:
                break
            if len(found) >= wanted:
                break
        return found

    def _pieces(
        self, sa: Snap, sb: Snap, chain: list[tuple[int, bool]]
    ) -> list[tuple[int, float, float, bool]]:
        """``(stretch, from_m, to_m, start_to_end)``: only the part between the clicks."""
        pieces: list[tuple[int, float, float, bool]] = []
        last_index = len(chain) - 1
        for position, (stretch, forward) in enumerate(chain):
            length = self.stretches[stretch].length_m
            if position == 0:
                low, high = (sa.offset_m, length) if forward else (0.0, sa.offset_m)
            elif position == last_index:
                low, high = (0.0, sb.offset_m) if forward else (sb.offset_m, length)
            else:
                low, high = 0.0, length
            if high - low >= 0.5:
                pieces.append((stretch, low, high, forward))
        return pieces

    def _towards(self, node: int, road: str) -> str | None:
        """Name of another named road at a junction: "towards ...". None if there is none."""
        for stretch, _other, _forward, _w in self._undirected_graph().get(node, ()):
            name = self.road_name(stretch)
            if name != road and name != "an unnamed road":
                return name
        return None

    def _fit_length(
        self, pieces: list[tuple[int, float, float, bool]], target: float
    ) -> list[tuple[int, float, float, bool]]:
        """Cut the selection back, or carry it on along the same road, to ``target`` metres.

        Carrying on follows the road of the same name at each junction, or else the
        straightest way on; it stops where the road ends."""
        target = max(target, MIN_SELECTION_M)
        pieces = list(pieces)
        total = sum(high - low for _, low, high, _f in pieces)
        while total > target + 1e-6 and pieces:
            stretch, low, high, forward = pieces[-1]
            cut = min(high - low, total - target)
            # the selection's far end is `high` when travelling start->end, else `low`
            pieces[-1] = (
                (stretch, low, high - cut, forward)
                if forward
                else (stretch, low + cut, high, forward)
            )
            total -= cut
            if pieces[-1][2] - pieces[-1][1] < 0.5:
                pieces.pop()
        used = {p[0] for p in pieces}
        while total < target - 1e-6 and pieces:
            stretch, low, high, forward = pieces[-1]
            item = self.stretches[stretch]
            if (forward and high < item.length_m - 0.5) or (not forward and low > 0.5):
                grow = min(target - total, (item.length_m - high) if forward else low)
                pieces[-1] = (
                    (stretch, low, high + grow, forward)
                    if forward
                    else (stretch, low - grow, high, forward)
                )
                total += grow
                continue
            node = item.end if forward else item.start
            heading = self._heading_into(item, forward)
            best: tuple[float, int, bool] | None = None
            for nxt, _other, nxt_forward, _w in self._undirected_graph().get(node, ()):
                if nxt in used or nxt == stretch:
                    continue
                turn = abs(
                    ((self._heading_out(self.stretches[nxt], nxt_forward) - heading) + 180) % 360
                    - 180
                )
                same = (
                    self.road_name(nxt) == self.road_name(stretch)
                    and self.road_name(nxt) != "an unnamed road"
                )
                score = turn - (90.0 if same else 0.0)
                if best is None or score < best[0]:
                    best = (score, nxt, nxt_forward)
            if best is None:
                break
            _, nxt, nxt_forward = best
            used.add(nxt)
            length = self.stretches[nxt].length_m
            grow = min(target - total, length)
            pieces.append(
                (nxt, 0.0, grow, True) if nxt_forward else (nxt, length - grow, length, False)
            )
            total += grow
        return pieces

    def _end_of(self, piece: tuple[int, float, float, bool], *, near: bool) -> dict[str, float]:
        """Where a piece of the selection begins (``near``) or finishes, in travel order."""
        stretch, low, high, forward = piece
        offset = (low if forward else high) if near else (high if forward else low)
        point = self._position(self.stretches[stretch], offset)
        return {"lat": point.latitude, "lon": point.longitude}

    def _heading_out(self, item: _Stretch, forward: bool) -> float:
        a, b = (item.coords[0], item.coords[1]) if forward else (item.coords[-1], item.coords[-2])
        return math.degrees(math.atan2((b[0] - a[0]) * self.cos_ref, b[1] - a[1])) % 360

    def _heading_into(self, item: _Stretch, forward: bool) -> float:
        a, b = (item.coords[-2], item.coords[-1]) if forward else (item.coords[1], item.coords[0])
        return math.degrees(math.atan2((b[0] - a[0]) * self.cos_ref, b[1] - a[1])) % 360

    def select_span(
        self,
        a: RoutePoint,
        b: RoutePoint,
        *,
        alternative: int = 0,
        max_snap_m: float = 40.0,
        length_m: float | None = None,
    ) -> dict[str, Any]:
        """The part of the road network between two clicks, and nothing more.

        The ends stay where the clicks fall on the road line (not moved to junctions).
        Returns every choice of road when there is more than one way to join them.
        """
        sa, sb = self.snap_any(a), self.snap_any(b)
        for snap, what in ((sa, "start"), (sb, "end")):
            if snap.distance_m > max_snap_m:
                raise RoutingError(
                    "OFF_ROAD",
                    f"The {what} is {snap.distance_m:.0f} m from the nearest mapped road. "
                    "Click on the road itself.",
                )
        if sa.stretch == sb.stretch:
            chains = [[(sa.stretch, sb.offset_m >= sa.offset_m)]]
            pieces_for = [
                [
                    (
                        sa.stretch,
                        min(sa.offset_m, sb.offset_m),
                        max(sa.offset_m, sb.offset_m),
                        chains[0][0][1],
                    )
                ]
            ]
        else:
            chains = self._paths_between(sa, sb)
            if not chains:
                raise RoutingError(
                    "NO_ROUTE", "Those two points aren't joined by mapped roads close together."
                )
            pieces_for = [self._pieces(sa, sb, chain) for chain in chains]
        options = []
        for pieces in pieces_for:
            options.append(
                {
                    "length_m": round(sum(hi - lo for _, lo, hi, _f in pieces), 1),
                    "roads": list(dict.fromkeys(self.road_name(i) for i, *_ in pieces)),
                }
            )
        chosen = pieces_for[min(max(alternative, 0), len(pieces_for) - 1)]
        if not chosen:
            raise RoutingError("ZERO_LENGTH", "Start and end are at the same place.")
        if length_m is not None:
            chosen = self._fit_length(chosen, length_m)
        segments: list[dict[str, Any]] = []
        for stretch, low, high, forward in chosen:
            item = self.stretches[stretch]
            points = self._slice(item, low, high)
            coords = [[p.longitude, p.latitude] for p in points]
            if not forward:
                coords.reverse()
            edge = item.forward if item.forward >= 0 else item.backward
            segments.append(
                {
                    "stretch_id": item.id,
                    "name": self.road_name(stretch),
                    "highway_class": self.edges[edge].highway_class if edge >= 0 else None,
                    "from_m": round(low, 1),
                    "to_m": round(high, 1),
                    "stretch_length_m": round(item.length_m, 1),
                    "length_m": round(high - low, 1),
                    "direction": "FORWARD" if forward else "BACKWARD",
                    "one_way_on_map": item.forward < 0 or item.backward < 0,
                    "mapped_directions": [
                        n
                        for n, e in (("FORWARD", item.forward), ("BACKWARD", item.backward))
                        if e >= 0
                    ],
                    "geometry": {"type": "LineString", "coordinates": coords},
                }
            )
        first_stretch, _lo, _hi, first_forward = chosen[0]
        last_stretch, _lo2, _hi2, last_forward = chosen[-1]
        # Junction names for "towards ...": ahead of the last piece, and behind the first.
        ahead = (
            self.stretches[last_stretch].end if last_forward else self.stretches[last_stretch].start
        )
        behind = (
            self.stretches[first_stretch].start
            if first_forward
            else self.stretches[first_stretch].end
        )
        main_road = self.road_name(first_stretch)
        near = {
            self.road_name(i)
            for i in self._stretches_near(sa.point, sa.distance_m + 10.0)
            if i != sa.stretch
        } - {self.road_name(sa.stretch), "an unnamed road"}
        return {
            "alternative": min(max(alternative, 0), len(pieces_for) - 1),
            "alternatives": options,
            "segments": segments,
            "length_m": round(sum(float(seg["length_m"]) for seg in segments), 1),
            "start_point": self._end_of(chosen[0], near=True),
            "end_point": self._end_of(chosen[-1], near=False),
            "snap_distance_m": round(max(sa.distance_m, sb.distance_m), 1),
            "towards_end": self._towards(ahead, main_road),
            "towards_start": self._towards(behind, main_road),
            "other_roads_near_start": sorted(near)[:4],
        }

    def stretch_summary(self, index: int, forward: bool | None = None) -> dict[str, Any]:
        item = self.stretches[index]
        coords = [[lon, lat] for lon, lat in item.coords]
        if forward is False:
            coords.reverse()
        edge = item.forward if item.forward >= 0 else item.backward
        return {
            "stretch_id": item.id,
            "name": self.road_name(index),
            "highway_class": self.edges[edge].highway_class if edge >= 0 else None,
            "length_m": round(item.length_m, 1),
            "one_way_on_map": item.forward < 0 or item.backward < 0,
            "mapped_directions": [
                name
                for name, e in (("FORWARD", item.forward), ("BACKWARD", item.backward))
                if e >= 0
            ],
            "direction": None if forward is None else ("FORWARD" if forward else "BACKWARD"),
            "geometry": {"type": "LineString", "coordinates": coords},
        }

    def road_name(self, stretch: int) -> str:
        item = self.stretches[stretch]
        for edge in (item.forward, item.backward):
            if edge >= 0 and self.edges[edge].name:
                return str(self.edges[edge].name)
        return "an unnamed road"

    # ------------------------------------------------------------------ output

    def _build_route(
        self,
        legs: list[tuple[int, float, float]],
        *,
        origin: RoutePoint,
        destination: RoutePoint,
        start: Snap,
        goal: Snap,
        vehicle: Vehicle,
        mode: RoutingMode,
        frame: str,
        now: datetime,
        depart_at: datetime,
        board: RoadConditions,
        started: float,
        expanded: int,
    ) -> CalculatedRoute:
        route_edges: list[TopologyEdge] = []
        coordinates: list[RoutePoint] = []
        edge_index: list[int] = []
        edge_start: list[float] = []
        edge_end: list[float] = []
        edge_span: list[tuple[float, float]] = []
        distance = duration = 0.0
        unknown_names: list[str] = []
        risk_weighted = 0.0
        has_risk = False
        slowed: dict[str, StretchEffect] = {}
        depart = depart_at.timestamp()
        for item, from_m, to_m in legs:
            stretch = self.stretches[self.e_stretch[item]]
            source = self.edges[item]
            fraction = abs(to_m - from_m) / stretch.length_m if stretch.length_m else 0.0
            if fraction <= 1e-9 and len(legs) > 1:
                continue
            span = (min(from_m, to_m), max(from_m, to_m))
            here = board.edge_condition(item, depart + duration, vehicle, span)
            if here.time_factor > 1.0 and here.effect is not None:
                slowed.setdefault(stretch.id, here.effect)
            geometry = tuple(self._slice(stretch, from_m, to_m))
            length = source.length_m * fraction
            distance += length
            edge_start.append(duration)
            duration += self.e_seconds[vehicle][item] * fraction * here.time_factor
            edge_end.append(duration)
            edge_index.append(item)
            edge_span.append(span)
            if self.e_access[vehicle][item] == ACCESS_UNKNOWN:
                unknown_names.append(source.name or source.highway_class)
            if source.flood_risk:
                has_risk = True
                risk_weighted += source.flood_risk.get(frame, 0.0) * length
            route_edges.append(self._topology_edge(source, geometry, length, fraction < 0.999))
            if coordinates and coordinates[-1] == geometry[0]:
                coordinates.extend(geometry[1:])
            else:
                coordinates.extend(geometry)
        warnings: list[str] = []
        if unknown_names:
            names = ", ".join(dict.fromkeys(unknown_names))
            warnings.append(
                f"OpenStreetMap doesn't say whether these roads suit {VEHICLE_LABEL[vehicle]}: "
                f"{names}. Check before you go."
            )
        explanation = [
            RouteExplanation(
                type="OPTIMIZATION_MODE",
                message="Shortest estimated travel time on mapped roads."
                if mode == RoutingMode.FASTEST
                else "Lowest cost after verified road-condition reports.",
            )
        ]
        for segment_id, effect in slowed.items():
            explanation.append(
                RouteExplanation(
                    type="SLOW_ROAD",
                    message=f"{effect.road_name or 'A road'} on this route is "
                    f"{describe_effect(effect, vehicle)}; the time includes the delay.",
                    segment_id=segment_id,
                    segment_name=effect.road_name,
                    source=effect.source.value,
                )
            )
        is_demo = self.info.source == "SIMULATED_DEMO"
        return CalculatedRoute(
            id=str(uuid.uuid4()),
            mode=mode,
            status="OK",
            origin=origin,
            destination=destination,
            snapped_origin=start.point,
            snapped_destination=goal.point,
            origin_snap_distance_m=start.distance_m,
            destination_snap_distance_m=goal.distance_m,
            edges=route_edges,
            coordinates=coordinates,
            distance_m=distance,
            duration_seconds=duration,
            risk_score=(
                max(0.0, min(1.0, risk_weighted / distance)) if has_risk and distance else None
            ),
            warnings=warnings,
            explanation=explanation,
            calculated_at=now,
            frame=frame,
            vehicle=vehicle,
            calculation_ms=(time.perf_counter() - started) * 1000,
            depart_at=depart_at,
            edge_index=edge_index,
            edge_start_s=edge_start,
            edge_end_s=edge_end,
            edge_span=edge_span,
            provenance={
                "topology_source": self.info.source,
                "import_version": self.info.import_version,
                "osm_base": self.info.osm_base.isoformat() if self.info.osm_base else None,
                "attribution": self.info.attribution,
                "risk_source": "MODELLED_DEMO" if is_demo else "NO_HAZARD_DATA",
                "speeds": "ESTIMATES from configuration, capped by OSM maxspeed",
                "algorithm": "time-dependent A*",
                "junctions_expanded": expanded,
                "conditions_version": board.version,
            },
        )

    def _topology_edge(
        self, source: EdgeInput, geometry: tuple[RoutePoint, ...], length: float, partial: bool
    ) -> TopologyEdge:
        return TopologyEdge(
            id=source.id,
            physical_segment_id=source.physical_segment_id,
            from_node=source.from_node,
            to_node=source.to_node,
            length_m=length,
            speed_kph=source.speeds_kph[0],
            speed_source=source.speed_source,
            name=source.name,
            highway_class=source.highway_class,
            geometry=geometry,
            one_way=source.one_way,
            bridge=source.bridge,
            flood_risk=dict(source.flood_risk or {}),
            provenance={**source.provenance, "partial": partial},
            layer=source.layer,
            access={vehicle: source.access[position] for position, vehicle in enumerate(VEHICLES)},
            vehicle_speeds_kph={
                vehicle: source.speeds_kph[position] for position, vehicle in enumerate(VEHICLES)
            },
            osm_way_ids=source.osm_way_ids,
        )

    # ------------------------------------------------------------------ stats

    def segment_exists(self, segment_id: str) -> bool:
        return segment_id in self.stretch_index

    def stats(self) -> dict[str, Any]:
        per_vehicle = {
            vehicle.value: sum(1 for code in self.e_access[vehicle] if code != ACCESS_NO)
            for vehicle in VEHICLES
        }
        lons = [lon for lon, _ in self.node_lonlat]
        lats = [lat for _, lat in self.node_lonlat]
        return {
            "junctions": len(self.node_ids),
            "stretches": len(self.stretches),
            "directed_edges": len(self.edges),
            "directed_edges_by_vehicle": per_vehicle,
            "bounds": {
                "west": min(lons, default=0.0),
                "south": min(lats, default=0.0),
                "east": max(lons, default=0.0),
                "north": max(lats, default=0.0),
            },
        }

    def largest_component_share(self, vehicle: Vehicle) -> float:
        """Share of usable junctions in the largest strongly connected component."""
        members, total = self._components(vehicle)
        return len(members) / total if total else 0.0

    def main_component(self, vehicle: Vehicle) -> set[int]:
        """Junctions from which every other one in the set can be reached and back."""
        cached = self._main_component.get(vehicle)
        if cached is None:
            cached, total = self._components(vehicle)
            self._main_component[vehicle] = cached
            self._usable_nodes[vehicle] = total
        return cached

    def _components(self, vehicle: Vehicle) -> tuple[set[int], int]:
        """Largest strongly connected component (iterative Tarjan) and usable node count."""
        usable = [
            [e for e in edges if self.e_access[vehicle][e] != ACCESS_NO] for edges in self.outgoing
        ]
        reached = {self.e_to[e] for edges in usable for e in edges}
        nodes = [n for n in range(len(self.node_ids)) if usable[n] or n in reached]
        index_of: dict[int, int] = {}
        low: dict[int, int] = {}
        on_stack: set[int] = set()
        stack: list[int] = []
        counter = 0
        largest: set[int] = set()
        for root in nodes:
            if root in index_of:
                continue
            work: list[tuple[int, int]] = [(root, 0)]
            index_of[root] = low[root] = counter
            counter += 1
            stack.append(root)
            on_stack.add(root)
            while work:
                node, position = work[-1]
                edges = usable[node]
                if position < len(edges):
                    work[-1] = (node, position + 1)
                    nxt = self.e_to[edges[position]]
                    if nxt not in index_of:
                        index_of[nxt] = low[nxt] = counter
                        counter += 1
                        stack.append(nxt)
                        on_stack.add(nxt)
                        work.append((nxt, 0))
                    elif nxt in on_stack:
                        low[node] = min(low[node], index_of[nxt])
                    continue
                work.pop()
                if work:
                    parent = work[-1][0]
                    low[parent] = min(low[parent], low[node])
                if low[node] == index_of[node]:
                    component: set[int] = set()
                    while True:
                        member = stack.pop()
                        on_stack.discard(member)
                        component.add(member)
                        if member == node:
                            break
                    if len(component) > len(largest):
                        largest = component
        return largest, len(nodes)
