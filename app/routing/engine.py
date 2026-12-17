"""Routing engine boundary: the API talks to this, not to the graph directly."""

from __future__ import annotations

from abc import ABC, abstractmethod

from app.domain.enums import RoutingMode, Vehicle
from app.routing.network import NetworkInfo, RoadNetwork, RoutingError
from app.routing.types import (
    CalculatedRoute,
    EvidenceRecord,
    RoutePoint,
    TopologyEdge,
    TopologyNode,
)

__all__ = ["InMemoryRoutingEngine", "NetworkRoutingEngine", "RoutingEngine", "RoutingError"]


class RoutingEngine(ABC):
    """Routing contract that can later be backed by pgRouting, Valhalla or OSRM."""

    @abstractmethod
    async def calculate_route(
        self,
        origin: RoutePoint,
        destination: RoutePoint,
        *,
        mode: RoutingMode,
        frame: str = "NOW",
        evidence: list[EvidenceRecord] | None = None,
        vehicle: Vehicle = Vehicle.CAR,
    ) -> CalculatedRoute:
        raise NotImplementedError


class NetworkRoutingEngine(RoutingEngine):
    """A* over an in-memory :class:`RoadNetwork` (real OSM data or the demo fixture)."""

    def __init__(self, network: RoadNetwork) -> None:
        self.network = network

    async def calculate_route(
        self,
        origin: RoutePoint,
        destination: RoutePoint,
        *,
        mode: RoutingMode,
        frame: str = "NOW",
        evidence: list[EvidenceRecord] | None = None,
        vehicle: Vehicle = Vehicle.CAR,
    ) -> CalculatedRoute:
        return self.network.route(
            origin,
            destination,
            vehicle=vehicle,
            mode=mode,
            frame=frame,
            evidence=evidence or [],
        )


class InMemoryRoutingEngine(NetworkRoutingEngine):
    """Engine over a hand-built topology, used for the demo fixture and in tests."""

    def __init__(
        self,
        nodes: list[TopologyNode],
        edges: list[TopologyEdge],
        info: NetworkInfo | None = None,
    ) -> None:
        super().__init__(RoadNetwork.from_topology(nodes, edges, info))
