"""Focused tests for the real-map router: stretches, access, A*, snapping, closures.

The fixtures are tiny hand-written OSM XML files run through the same parser,
stretch builder and router as the real Kathmandu import.
"""

from __future__ import annotations

import io
from datetime import UTC, datetime, timedelta

import pytest

from app.domain.enums import (
    EvidenceStatus,
    RoadCondition,
    RoadEvidenceSource,
    RoutingMode,
    Vehicle,
)
from app.routing.importer import Bounds, network_from_extract, overpass_query
from app.routing.network import RoadNetwork, RoutingError
from app.routing.osm_network import build_stretches, mode_access, parse_osm_xml, stretch_id
from app.routing.types import EvidenceRecord, RoutePoint

LAT = 27.700


def _osm(
    nodes: dict[int, tuple[float, float]], ways: list[tuple[int, list[int], dict[str, str]]]
) -> io.BytesIO:
    parts = ['<?xml version="1.0"?><osm version="0.6">']
    parts += [f'<node id="{i}" lat="{lat}" lon="{lon}"/>' for i, (lon, lat) in nodes.items()]
    for way_id, refs, tags in ways:
        parts.append(f'<way id="{way_id}">')
        parts += [f'<nd ref="{ref}"/>' for ref in refs]
        parts += [f'<tag k="{k}" v="{v}"/>' for k, v in tags.items()]
        parts.append("</way>")
    parts.append("</osm>")
    return io.BytesIO("".join(parts).encode())


def _network(
    nodes: dict[int, tuple[float, float]], ways: list[tuple[int, list[int], dict[str, str]]]
) -> RoadNetwork:
    return network_from_extract(parse_osm_xml(_osm(nodes, ways)))


def _closure(segment: str) -> EvidenceRecord:
    now = datetime.now(tz=UTC)
    return EvidenceRecord(
        id=f"closure-{segment}",
        source_type=RoadEvidenceSource.MUNICIPALITY_REPORT,
        physical_segment_id=segment,
        condition=RoadCondition.IMPASSABLE,
        confidence=1.0,
        status=EvidenceStatus.VERIFIED,
        observed_at=now - timedelta(minutes=5),
        expires_at=now + timedelta(hours=1),
        provenance={"source": "test"},
    )


def _pt(lon: float, lat: float = LAT) -> RoutePoint:
    return RoutePoint(latitude=lat, longitude=lon)


# A main road A-B-C-D (one OSM way) with a northern loop joining B and C.
MAIN_NODES = {
    1: (85.300, LAT),
    2: (85.302, LAT),
    3: (85.304, LAT),
    4: (85.306, LAT),
    5: (85.302, LAT + 0.002),
    6: (85.304, LAT + 0.002),
}
MAIN_WAYS = [
    (100, [1, 2, 3, 4], {"highway": "residential", "name": "Main Road"}),
    (101, [2, 5, 6, 3], {"highway": "residential", "name": "North Lane"}),
]


def _main() -> tuple[RoadNetwork, str, str, str]:
    network = _network(MAIN_NODES, MAIN_WAYS)
    return network, stretch_id([1, 2]), stretch_id([2, 3]), stretch_id([3, 4])


def _segments(route: object) -> list[str]:
    return [edge.physical_segment_id for edge in route.edges]  # type: ignore[attr-defined]


def test_stretches_split_at_junctions_with_stable_ids_shared_by_both_directions() -> None:
    network, ab, bc, cd = _main()
    assert {s.id for s in network.stretches} == {ab, bc, cd, stretch_id([2, 5, 6, 3])}
    assert stretch_id([3, 2]) == bc  # same ID whichever way it is read
    directions = [e.id for e in network.edges if e.physical_segment_id == bc]
    assert sorted(directions) == [f"{bc}:b", f"{bc}:f"]
    assert all(
        e.osm_way_ids == (100,) for e in network.edges if e.physical_segment_id in {ab, bc, cd}
    )


def test_ways_joined_end_to_end_merge_into_one_stretch_and_keep_both_way_ids() -> None:
    nodes = {1: (85.300, LAT), 2: (85.301, LAT), 3: (85.302, LAT)}
    ways = [
        (7, [1, 2], {"highway": "residential", "name": "Ring"}),
        (8, [2, 3], {"highway": "residential", "name": "Ring"}),
    ]
    stretches = build_stretches(parse_osm_xml(_osm(nodes, ways)))
    assert len(stretches) == 1
    assert stretches[0].nodes == [1, 2, 3]
    assert stretches[0].osm_way_ids == [7, 8]


def test_closing_one_stretch_blocks_both_directions_but_not_the_rest_of_the_road() -> None:
    network, ab, bc, cd = _main()
    closed = [_closure(bc)]
    east = network.route(
        _pt(85.300), _pt(85.306), vehicle=Vehicle.CAR, mode=RoutingMode.FASTEST, evidence=closed
    )
    west = network.route(
        _pt(85.306), _pt(85.300), vehicle=Vehicle.CAR, mode=RoutingMode.FASTEST, evidence=closed
    )
    for route in (east, west):
        assert bc not in _segments(route)
        assert ab in _segments(route) and cd in _segments(route)  # same OSM way, still open
    open_route = network.route(
        _pt(85.300), _pt(85.306), vehicle=Vehicle.CAR, mode=RoutingMode.FASTEST
    )
    assert _segments(open_route) == [ab, bc, cd]


def test_trip_starting_at_junction_beside_closure_finds_the_detour() -> None:
    network, _, bc, cd = _main()
    route = network.route(
        _pt(85.302),
        _pt(85.306),
        vehicle=Vehicle.CAR,
        mode=RoutingMode.SAFEST,
        evidence=[_closure(bc)],
    )
    assert bc not in _segments(route)
    assert _segments(route) == [stretch_id([2, 5, 6, 3]), cd]


def test_overlap_protection_blocks_road_drawn_on_top_but_not_bridge_or_parallel_road() -> None:
    nodes = {
        **MAIN_NODES,
        10: (85.3021, LAT),  # duplicate road drawn along B-C
        11: (85.3039, LAT),
        12: (85.3021, LAT + 0.0001),  # parallel road ~11 m north
        13: (85.3039, LAT + 0.0001),
        14: (85.3025, LAT - 0.0005),  # bridge crossing over B-C
        15: (85.3025, LAT + 0.0005),
    }
    ways = [
        *MAIN_WAYS,
        (102, [10, 11], {"highway": "service"}),
        (103, [12, 13], {"highway": "service"}),
        (104, [14, 15], {"highway": "service", "bridge": "yes", "layer": "1"}),
    ]
    network = _network(nodes, ways)
    closed = network.stretch_index[stretch_id([2, 3])]
    blocked = {network.stretches[i].id for i in network.overlapping(closed)}
    assert blocked == {stretch_id([10, 11])}


def test_one_way_road_is_respected() -> None:
    nodes = {1: (85.300, LAT), 2: (85.302, LAT), 3: (85.301, LAT + 0.003)}
    ways = [
        (1, [1, 2], {"highway": "residential", "oneway": "yes"}),
        (2, [2, 3, 1], {"highway": "residential"}),
    ]
    network = _network(nodes, ways)
    with_flow = network.route(
        _pt(85.300), _pt(85.302), vehicle=Vehicle.CAR, mode=RoutingMode.FASTEST
    )
    against = network.route(_pt(85.302), _pt(85.300), vehicle=Vehicle.CAR, mode=RoutingMode.FASTEST)
    assert _segments(with_flow) == [stretch_id([1, 2])]
    assert stretch_id([1, 2]) not in _segments(against)
    walking = network.route(
        _pt(85.302), _pt(85.300), vehicle=Vehicle.FOOT, mode=RoutingMode.FASTEST
    )
    assert _segments(walking) == [stretch_id([1, 2])]  # oneway doesn't bind pedestrians


def test_narrow_galli_is_used_by_motorbikes_but_not_cars() -> None:
    nodes = {1: (85.300, LAT), 2: (85.302, LAT), 3: (85.301, LAT + 0.004)}
    galli = {"highway": "residential", "width": "2", "galli": "yes"}
    ways = [(1, [1, 2], galli), (2, [1, 3, 2], {"highway": "residential"})]
    assert mode_access(galli, "car").value == "no"
    assert mode_access(galli, "motorcycle").value == "yes"
    network = _network(nodes, ways)
    car = network.route(_pt(85.300), _pt(85.302), vehicle=Vehicle.CAR, mode=RoutingMode.FASTEST)
    bike = network.route(
        _pt(85.300), _pt(85.302), vehicle=Vehicle.MOTORCYCLE, mode=RoutingMode.FASTEST
    )
    assert _segments(car) == [stretch_id([1, 3, 2])]
    assert _segments(bike) == [stretch_id([1, 2])]


def test_unclear_tags_are_unknown_not_guessed() -> None:
    assert mode_access({"highway": "track"}, "car").value == "unknown"
    assert mode_access({"highway": "residential", "access": "permit"}, "car").value == "unknown"
    assert mode_access({"highway": "footway", "access": "yes"}, "car").value == "no"
    assert (
        mode_access({"highway": "residential", "motor_vehicle": "no"}, "motorcycle").value == "no"
    )


def test_start_and_end_snap_to_the_middle_of_a_road() -> None:
    network, ab, bc, _ = _main()
    # Clicks 20 m south of the middle of A-B and of B-C.
    start, end = _pt(85.301, LAT - 0.00018), _pt(85.303, LAT - 0.00018)
    route = network.route(start, end, vehicle=Vehicle.CAR, mode=RoutingMode.FASTEST)
    assert route.snapped_origin is not None and route.snapped_destination is not None
    assert route.snapped_origin.latitude == pytest.approx(LAT)
    assert route.snapped_origin.longitude == pytest.approx(85.301, abs=1e-6)
    assert route.snapped_destination.longitude == pytest.approx(85.303, abs=1e-6)
    assert route.origin_snap_distance_m == pytest.approx(20, abs=1)
    assert _segments(route) == [ab, bc]
    assert route.distance_m == pytest.approx(network.stretches[0].length_m, rel=0.02)
    assert route.coordinates[0] == route.snapped_origin


def test_same_stretch_trip_and_far_click_errors() -> None:
    network, _, bc, _ = _main()
    route = network.route(_pt(85.3025), _pt(85.3035), vehicle=Vehicle.CAR, mode=RoutingMode.FASTEST)
    assert _segments(route) == [bc]
    assert route.distance_m == pytest.approx(98, abs=3)
    with pytest.raises(RoutingError) as error:
        network.route(_pt(85.40), _pt(85.302), vehicle=Vehicle.CAR, mode=RoutingMode.FASTEST)
    assert error.value.code == "SNAP_DISTANCE_EXCEEDED"


def test_a_star_matches_exhaustive_search() -> None:
    """A* must give the same cost as a plain Dijkstra over a grid with mixed speeds."""
    import heapq

    nodes: dict[int, tuple[float, float]] = {}
    ways: list[tuple[int, list[int], dict[str, str]]] = []
    size = 6
    for i in range(size):
        for j in range(size):
            nodes[i * size + j + 1] = (85.300 + 0.001 * j, LAT + 0.001 * i)
    classes = ["primary", "residential", "tertiary", "service"]
    way_id = 1
    for i in range(size):
        ways.append((way_id, [i * size + j + 1 for j in range(size)], {"highway": classes[i % 4]}))
        way_id += 1
    for j in range(size):
        ways.append(
            (way_id, [i * size + j + 1 for i in range(size)], {"highway": classes[(j + 1) % 4]})
        )
        way_id += 1
    network = _network(nodes, ways)
    seconds = network.e_seconds[Vehicle.CAR]
    start = network._node_index["1"]
    goal = network._node_index[str(size * size)]
    best = {start: 0.0}
    heap = [(0.0, start)]
    while heap:
        cost, node = heapq.heappop(heap)
        if cost > best[node]:
            continue
        for edge in network.outgoing[node]:
            candidate = cost + seconds[edge]
            if candidate < best.get(network.e_to[edge], float("inf")):
                best[network.e_to[edge]] = candidate
                heapq.heappush(heap, (candidate, network.e_to[edge]))
    route = network.route(
        _pt(*nodes[1][:1], nodes[1][1]),
        _pt(nodes[size * size][0], nodes[size * size][1]),
        vehicle=Vehicle.CAR,
        mode=RoutingMode.FASTEST,
    )
    assert route.duration_seconds == pytest.approx(best[goal], rel=1e-6)


def test_overpass_box_uses_south_west_north_east_order() -> None:
    query = overpass_query(Bounds(west=85.18, south=27.57, east=85.56, north=27.83))
    assert "(27.57,85.18,27.83,85.56)" in query
