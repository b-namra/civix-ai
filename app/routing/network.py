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
4. **Closures.** A verified closure removes its stretch (both directions).
   A different stretch is also removed only if it genuinely overlaps the closed
   one: at least ``routing_overlap_min_length_m`` of it lies within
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

from app.domain.enums import RoutingMode, Vehicle
from app.infrastructure.config import settings
from app.routing.evidence import condition_multiplier, influences_routing, is_hard_closure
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
VEHICLES = (Vehicle.CAR, Vehicle.MOTORCYCLE, Vehicle.FOOT)
ACCESS_NO, ACCESS_YES, ACCESS_UNKNOWN = 0, 1, 2
_ACCESS_CODE = {"no": ACCESS_NO, "yes": ACCESS_YES, "unknown": ACCESS_UNKNOWN}
VEHICLE_LABEL = {Vehicle.CAR: "cars", Vehicle.MOTORCYCLE: "motorbikes", Vehicle.FOOT: "walking"}


class RoutingError(ValueError):
    """A stable routing failure surfaced by the application API."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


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

    def closures(
        self, evidence: Sequence[EvidenceRecord], now: datetime
    ) -> tuple[set[int], set[int]]:
        """Return (closed stretches, stretches blocked because they overlap one)."""
        closed = {
            self.stretch_index[record.physical_segment_id]
            for record in evidence
            if record.physical_segment_id in self.stretch_index and is_hard_closure(record, now)
        }
        overlap: set[int] = set()
        for index in closed:
            overlap |= self.overlapping(index)
        return closed, overlap - closed

    def blocked_segment_ids(self, evidence: Sequence[EvidenceRecord], now: datetime) -> set[str]:
        """Stretch IDs that routing must not use: closed ones and ones overlapping them.

        Planning and rerouting both use this, so they can't disagree about a road.
        """
        closed, overlap = self.closures(evidence, now)
        return {self.stretches[i].id for i in closed | overlap}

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
    ) -> CalculatedRoute:
        started = time.perf_counter()
        now = datetime.now(tz=UTC)
        closed, overlap = self.closures(evidence, now)
        blocked = closed | overlap
        start = self.snap(origin, vehicle, blocked)
        goal = self.snap(destination, vehicle, blocked)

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
        seconds = self.e_seconds[vehicle]
        access = self.e_access[vehicle]

        def cost(edge: int, fraction: float = 1.0) -> float:
            value = seconds[edge] * fraction
            if access[edge] == ACCESS_UNKNOWN:
                value *= unknown_factor
            value *= multipliers.get(self.e_stretch[edge], 1.0)
            flood = self.edges[edge].flood_risk
            if mode == RoutingMode.SAFEST and flood:
                value *= 1.0 + max(0.0, min(1.0, flood.get(frame, 0.0))) * 4.0
            return value

        # Virtual links: snapped origin -> stretch ends; stretch ends -> snapped goal.
        sources: list[tuple[float, int, int, float]] = []  # (cost, node, edge, fraction)
        s = self.stretches[start.stretch]
        for edge, node, fraction in (
            (s.forward, s.end, 1 - start.offset_m / s.length_m if s.length_m else 0.0),
            (s.backward, s.start, start.offset_m / s.length_m if s.length_m else 0.0),
        ):
            if edge >= 0 and math.isfinite(seconds[edge]):
                sources.append((cost(edge, fraction), node, edge, fraction))
        sinks: dict[int, tuple[float, int, float]] = {}  # node -> (cost, edge, fraction)
        g_stretch = self.stretches[goal.stretch]
        for edge, node, fraction in (
            (
                g_stretch.forward,
                g_stretch.start,
                goal.offset_m / g_stretch.length_m if g_stretch.length_m else 0.0,
            ),
            (
                g_stretch.backward,
                g_stretch.end,
                1 - goal.offset_m / g_stretch.length_m if g_stretch.length_m else 0.0,
            ),
        ):
            if edge >= 0 and math.isfinite(seconds[edge]):
                value = cost(edge, fraction)
                if node not in sinks or value < sinks[node][0]:
                    sinks[node] = (value, edge, fraction)

        best_total = math.inf
        best_plan: tuple[str, Any] | None = None
        if start.stretch == goal.stretch:
            for edge, ok in (
                (s.forward, goal.offset_m >= start.offset_m),
                (s.backward, goal.offset_m <= start.offset_m),
            ):
                if edge >= 0 and ok and math.isfinite(seconds[edge]) and s.length_m:
                    fraction = abs(goal.offset_m - start.offset_m) / s.length_m
                    value = cost(edge, fraction)
                    if value < best_total:
                        best_total, best_plan = value, ("direct", (edge, fraction))

        factor = (
            0.98 * min(1.0, min(multipliers.values(), default=1.0)) / self.max_speed_mps[vehicle]
        )
        gx, gy = self._xy((goal.point.longitude, goal.point.latitude))
        node_xy = self.node_lonlat

        def heuristic(node: int) -> float:
            lon, lat = node_xy[node]
            return math.hypot(lon * DEG_M * self.cos_ref - gx, lat * DEG_M - gy) * factor

        g: dict[int, float] = {}
        previous: dict[int, int] = {}  # node -> edge used to reach it (-1: from origin)
        first_edge: dict[int, tuple[int, float]] = {}
        heap: list[tuple[float, float, int]] = []
        for value, node, edge, fraction in sources:
            if value < g.get(node, math.inf):
                g[node] = value
                previous[node] = -1
                first_edge[node] = (edge, fraction)
                heapq.heappush(heap, (value + heuristic(node), value, node))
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
            sink = sinks.get(node)
            if sink is not None and value + sink[0] < best_total:
                best_total = value + sink[0]
                best_sink = node
                best_plan = ("graph", node)
            for edge in self.outgoing[node]:
                if self.e_stretch[edge] in blocked or not math.isfinite(seconds[edge]):
                    continue
                target = self.e_to[edge]
                candidate = value + cost(edge)
                if candidate < g.get(target, math.inf):
                    g[target] = candidate
                    previous[target] = edge
                    heapq.heappush(heap, (candidate + heuristic(target), candidate, target))

        if best_plan is None:
            if blocked:
                raise RoutingError(
                    "NO_SAFE_ROUTE",
                    "Every connected route is cut by a verified closure.",
                )
            raise RoutingError(
                "NO_ROUTE",
                f"These two points aren't connected by roads usable by {VEHICLE_LABEL[vehicle]}.",
            )

        legs: list[tuple[int, float, float]] = []  # (edge, from offset, to offset) per stretch
        if best_plan[0] == "direct":
            edge, _ = best_plan[1]
            legs.append((edge, start.offset_m, goal.offset_m))
        else:
            assert best_sink is not None
            chain: list[int] = []
            cursor = best_sink
            while previous[cursor] != -1:
                chain.append(previous[cursor])
                cursor = self.e_from[previous[cursor]]
            chain.reverse()
            edge, _ = first_edge[cursor]
            legs.append((edge, start.offset_m, s.length_m if self.e_along[edge] else 0.0))
            for item in chain:
                stretch = self.stretches[self.e_stretch[item]]
                legs.append(
                    (item, 0.0, stretch.length_m)
                    if self.e_along[item]
                    else (item, stretch.length_m, 0.0)
                )
            _, sink_edge, _ = sinks[best_sink]
            legs.append(
                (sink_edge, 0.0 if self.e_along[sink_edge] else g_stretch.length_m, goal.offset_m)
            )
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
            closed=closed,
            overlap=overlap,
            started=started,
            expanded=expanded,
        )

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
        closed: set[int],
        overlap: set[int],
        started: float,
        expanded: int,
    ) -> CalculatedRoute:
        route_edges: list[TopologyEdge] = []
        coordinates: list[RoutePoint] = []
        distance = duration = 0.0
        unknown_names: list[str] = []
        risk_weighted = 0.0
        has_risk = False
        for edge_index, from_m, to_m in legs:
            stretch = self.stretches[self.e_stretch[edge_index]]
            source = self.edges[edge_index]
            fraction = abs(to_m - from_m) / stretch.length_m if stretch.length_m else 0.0
            if fraction <= 1e-9 and len(legs) > 1:
                continue
            geometry = tuple(self._slice(stretch, from_m, to_m))
            length = source.length_m * fraction
            distance += length
            duration += self.e_seconds[vehicle][edge_index] * fraction
            if self.e_access[vehicle][edge_index] == ACCESS_UNKNOWN:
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
        for index in sorted(overlap):
            explanation.append(
                RouteExplanation(
                    type="OVERLAPPING_CLOSURE",
                    message="Avoids a road drawn on top of a closed stretch.",
                    segment_id=self.stretches[index].id,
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
            provenance={
                "topology_source": self.info.source,
                "import_version": self.info.import_version,
                "osm_base": self.info.osm_base.isoformat() if self.info.osm_base else None,
                "attribution": self.info.attribution,
                "risk_source": "MODELLED_DEMO" if is_demo else "NO_HAZARD_DATA",
                "speeds": "ESTIMATES from configuration, capped by OSM maxspeed",
                "algorithm": "A*",
                "junctions_expanded": expanded,
                "closed_stretches": sorted(self.stretches[i].id for i in closed),
                "overlap_blocked_stretches": sorted(self.stretches[i].id for i in overlap),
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
