"""Replaceable directed-graph routing engine with geometric hazard validation."""

from __future__ import annotations

import heapq
import uuid
from abc import ABC, abstractmethod
from collections import defaultdict
from datetime import UTC, datetime

from app.domain.enums import RoutingMode
from app.infrastructure.config import settings
from app.routing.evidence import condition_multiplier, is_hard_closure
from app.routing.geometry import haversine_m, polyline_distance_m
from app.routing.types import (
    CalculatedRoute,
    EvidenceRecord,
    RouteExplanation,
    RoutePoint,
    TopologyEdge,
    TopologyNode,
)


class RoutingError(ValueError):
    """A stable routing failure surfaced by the application API."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class RoutingEngine(ABC):
    """Routing contract that can later be backed by pgRouting, Valhalla or OSRM."""

    @abstractmethod
    async def calculate_route(
        self,
        origin: RoutePoint,
        destination: RoutePoint,
        *,
        mode: RoutingMode,
        frame: str,
        evidence: list[EvidenceRecord],
    ) -> CalculatedRoute:
        raise NotImplementedError


class InMemoryRoutingEngine(RoutingEngine):
    """Cached topology engine for deterministic demo and test operation."""

    def __init__(self, nodes: list[TopologyNode], edges: list[TopologyEdge]) -> None:
        self.nodes = {node.id: node for node in nodes}
        self.edges = {edge.id: edge for edge in edges}
        self.outgoing: dict[str, list[TopologyEdge]] = defaultdict(list)
        self.incoming: dict[str, list[TopologyEdge]] = defaultdict(list)
        self.by_segment: dict[str, list[TopologyEdge]] = defaultdict(list)
        for edge in edges:
            self.outgoing[edge.from_node].append(edge)
            self.incoming[edge.to_node].append(edge)
            self.by_segment[edge.physical_segment_id].append(edge)

    def snap(self, point: RoutePoint, *, origin: bool) -> tuple[TopologyNode, float]:
        candidates = [
            node
            for node in self.nodes.values()
            if (self.outgoing[node.id] if origin else self.incoming[node.id])
        ]
        if not candidates:
            raise RoutingError("NO_ROUTABLE_NODES", "Routing topology has no usable nodes.")
        node = min(candidates, key=lambda item: haversine_m(point, item.point))
        distance = haversine_m(point, node.point)
        if distance > settings.routing_max_snap_distance_m:
            raise RoutingError(
                "SNAP_DISTANCE_EXCEEDED",
                f"No routable road found within {settings.routing_max_snap_distance_m:.0f} m.",
            )
        return node, distance

    def _blocked_segments(self, evidence: list[EvidenceRecord], now: datetime) -> set[str]:
        return {record.physical_segment_id for record in evidence if is_hard_closure(record, now)}

    def _weight(
        self,
        edge: TopologyEdge,
        mode: RoutingMode,
        frame: str,
        evidence: list[EvidenceRecord],
        now: datetime,
    ) -> float:
        base_seconds = edge.length_m / max(edge.speed_kph * 1000 / 3600, 0.1)
        if mode == RoutingMode.FASTEST:
            return base_seconds
        flood_multiplier = 1.0 + max(0.0, min(1.0, edge.flood_risk.get(frame, 0.0))) * 4.0
        return (
            base_seconds
            * flood_multiplier
            * condition_multiplier(evidence, edge.physical_segment_id, now)
        )

    def _shortest_path(
        self,
        start: str,
        end: str,
        *,
        mode: RoutingMode,
        frame: str,
        evidence: list[EvidenceRecord],
        excluded_edges: set[str],
        now: datetime,
    ) -> list[TopologyEdge] | None:
        blocked_segments = self._blocked_segments(evidence, now)
        distance: dict[str, float] = {start: 0.0}
        previous: dict[str, TopologyEdge] = {}
        queue: list[tuple[float, str]] = [(0.0, start)]
        while queue:
            current_cost, node_id = heapq.heappop(queue)
            if current_cost != distance.get(node_id):
                continue
            if node_id == end:
                break
            for edge in self.outgoing[node_id]:
                if edge.id in excluded_edges or edge.physical_segment_id in blocked_segments:
                    continue
                candidate = current_cost + self._weight(edge, mode, frame, evidence, now)
                if candidate < distance.get(edge.to_node, float("inf")):
                    distance[edge.to_node] = candidate
                    previous[edge.to_node] = edge
                    heapq.heappush(queue, (candidate, edge.to_node))
        if end not in distance:
            return None
        path: list[TopologyEdge] = []
        cursor = end
        while cursor != start:
            edge = previous[cursor]
            path.append(edge)
            cursor = edge.from_node
        path.reverse()
        return path

    def _crossing_edges(
        self,
        path: list[TopologyEdge],
        blocked_segments: set[str],
    ) -> list[str]:
        hazards = [edge for segment in blocked_segments for edge in self.by_segment[segment]][:]
        crossing: list[str] = []
        for edge in path:
            if any(
                edge.physical_segment_id != hazard.physical_segment_id
                and polyline_distance_m(edge.geometry, hazard.geometry)
                < settings.routing_safety_buffer_m
                for hazard in hazards
            ):
                crossing.append(edge.id)
        return crossing

    @staticmethod
    def _coordinates(path: list[TopologyEdge]) -> list[RoutePoint]:
        coordinates: list[RoutePoint] = []
        for edge in path:
            points = list(edge.geometry)
            if coordinates and points and coordinates[-1] == points[0]:
                coordinates.extend(points[1:])
            else:
                coordinates.extend(points)
        return coordinates

    async def calculate_route(
        self,
        origin: RoutePoint,
        destination: RoutePoint,
        *,
        mode: RoutingMode,
        frame: str = "NOW",
        evidence: list[EvidenceRecord] | None = None,
    ) -> CalculatedRoute:
        records = evidence or []
        now = datetime.now(tz=UTC)
        start, start_distance = self.snap(origin, origin=True)
        end, end_distance = self.snap(destination, origin=False)
        excluded: set[str] = set()
        path: list[TopologyEdge] | None = None
        blocked_segments = self._blocked_segments(records, now)
        attempts = settings.routing_max_hazard_retries if mode == RoutingMode.SAFEST else 1
        for _ in range(attempts):
            path = self._shortest_path(
                start.id,
                end.id,
                mode=mode,
                frame=frame,
                evidence=records,
                excluded_edges=excluded,
                now=now,
            )
            if path is None:
                break
            crossing = (
                self._crossing_edges(path, blocked_segments) if mode == RoutingMode.SAFEST else []
            )
            if not crossing:
                break
            excluded.update(crossing)
            path = None
        if path is None:
            code = "NO_SAFE_ROUTE" if mode == RoutingMode.SAFEST else "NO_ROUTE"
            raise RoutingError(
                code,
                "No verified hazard-free route is available."
                if mode == RoutingMode.SAFEST
                else "No connected route is available.",
            )
        distance_m = sum(edge.length_m for edge in path)
        duration = sum(edge.length_m / max(edge.speed_kph * 1000 / 3600, 0.1) for edge in path)
        route_risk = (
            sum(edge.flood_risk.get(frame, 0.0) * edge.length_m for edge in path) / distance_m
            if distance_m
            else 0.0
        )
        explanation = [
            RouteExplanation(
                type="OPTIMIZATION_MODE",
                message="Shortest expected travel time on known roads."
                if mode == RoutingMode.FASTEST
                else "Lowest generalized cost after flood and verified road-condition penalties.",
            )
        ]
        return CalculatedRoute(
            id=str(uuid.uuid4()),
            mode=mode,
            status="OK",
            origin=origin,
            destination=destination,
            snapped_origin=start.point,
            snapped_destination=end.point,
            origin_snap_distance_m=start_distance,
            destination_snap_distance_m=end_distance,
            edges=path,
            coordinates=self._coordinates(path),
            distance_m=distance_m,
            duration_seconds=duration,
            risk_score=max(0.0, min(1.0, route_risk)),
            warnings=[],
            explanation=explanation,
            calculated_at=now,
            frame=frame,
            provenance={
                "topology_source": "SIMULATED_DEMO"
                if settings.routing_demo_mode
                else "OpenStreetMap",
                "risk_source": "MODELLED_DEMO",
                "safety_buffer_m": settings.routing_safety_buffer_m,
                "max_hazard_retries": settings.routing_max_hazard_retries,
                "disclaimer": (
                    "Prototype risk parameters are not calibrated flood-depth or "
                    "safety coefficients."
                ),
            },
        )
