"""Deterministic Kathmandu routing topology for dependency-free demo mode.

Coordinates follow real Kathmandu locations, but topology, edge risk and travel
attributes are SIMULATED fixtures and must not be represented as OSM facts.
"""

from __future__ import annotations

from app.routing.geometry import haversine_m
from app.routing.types import RoutePoint, TopologyEdge, TopologyNode


def build_demo_topology() -> tuple[list[TopologyNode], list[TopologyEdge]]:
    points = {
        "kalanki": RoutePoint(27.6931, 85.2811),
        "balkhu": RoutePoint(27.6845, 85.2960),
        "teku": RoutePoint(27.6924, 85.3006),
        "thapathali": RoutePoint(27.6907, 85.3190),
        "kuleshwor": RoutePoint(27.6905, 85.2898),
        "kalimati": RoutePoint(27.6990, 85.2970),
        "tripureshwor": RoutePoint(27.6950, 85.3130),
        "koteshwor": RoutePoint(27.6787, 85.3498),
    }
    nodes = [TopologyNode(id=node_id, point=point) for node_id, point in points.items()]
    edges: list[TopologyEdge] = []

    def connect(
        segment: str,
        start: str,
        end: str,
        name: str,
        road_class: str,
        speed: float,
        risk: float,
        *,
        one_way: bool = False,
        bridge: bool = False,
        stretch: float = 1.12,
    ) -> None:
        length = haversine_m(points[start], points[end]) * stretch
        flood_risk = {
            "-3H": risk * 0.4,
            "-1H": risk * 0.7,
            "NOW": risk,
            "+1H": min(1.0, risk * 1.1),
            "+3H": min(1.0, risk * 1.25),
            "+6H": min(1.0, risk * 1.15),
        }

        def directed(edge_id: str, start_node: str, end_node: str) -> TopologyEdge:
            return TopologyEdge(
                id=edge_id,
                from_node=start_node,
                to_node=end_node,
                geometry=(points[start_node], points[end_node]),
                physical_segment_id=segment,
                length_m=length,
                speed_kph=speed,
                speed_source=f"SIMULATED class default ({road_class})",
                name=name,
                highway_class=road_class,
                one_way=one_way,
                bridge=bridge,
                flood_risk=flood_risk,
                provenance={"source": "SIMULATED_DEMO", "not_osm": True},
            )
        edges.append(
            directed(f"{segment}:forward", start, end)
        )
        if not one_way:
            edges.append(
                directed(f"{segment}:reverse", end, start)
            )

    # Direct corridor: fastest in normal conditions, exposed around Balkhu/Teku.
    connect("kalanki-balkhu", "kalanki", "balkhu", "Ring Road", "primary", 38, 0.18)
    connect(
        "balkhu-bridge",
        "balkhu",
        "teku",
        "Balkhu Bridge approach",
        "secondary",
        32,
        0.92,
        bridge=True,
    )
    connect("teku-thapathali", "teku", "thapathali", "Tripura Marg", "primary", 36, 0.62)

    # Slightly longer lower-risk alternative.
    connect(
        "kalanki-kuleshwor",
        "kalanki",
        "kuleshwor",
        "Kuleshwor Road",
        "secondary",
        31,
        0.10,
        stretch=1.4,
    )
    connect(
        "kuleshwor-kalimati",
        "kuleshwor",
        "kalimati",
        "Kuleshwor Marg",
        "secondary",
        30,
        0.08,
        stretch=1.4,
    )
    connect(
        "kalimati-tripureshwor",
        "kalimati",
        "tripureshwor",
        "Kalimati Road",
        "primary",
        34,
        0.12,
        stretch=1.4,
    )
    connect(
        "tripureshwor-thapathali",
        "tripureshwor",
        "thapathali",
        "Thapathali Road",
        "primary",
        34,
        0.10,
        stretch=1.4,
    )
    connect("thapathali-koteshwor", "thapathali", "koteshwor", "Araniko Highway", "trunk", 45, 0.16)
    return nodes, edges


DEMO_LOCATIONS: dict[str, RoutePoint] = {
    "Kalanki": RoutePoint(27.6931, 85.2811),
    "Balkhu": RoutePoint(27.6845, 85.2960),
    "Teku": RoutePoint(27.6924, 85.3006),
    "Thapathali": RoutePoint(27.6907, 85.3190),
    "Koteshwor": RoutePoint(27.6787, 85.3498),
}
