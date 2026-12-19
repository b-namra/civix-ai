"""Routing engine tests on the demo fixture and small hand-built graphs."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.domain.enums import (
    EvidenceStatus,
    RoadCondition,
    RoadEvidenceSource,
    RoutingMode,
    Vehicle,
)
from app.routing.demo import DEMO_LOCATIONS, build_demo_topology
from app.routing.engine import InMemoryRoutingEngine, RoutingError
from app.routing.risk import calculate_risk
from app.routing.types import EvidenceRecord, RoutePoint, TopologyEdge, TopologyNode


def _edge(
    edge_id: str,
    segment: str,
    start: TopologyNode,
    end: TopologyNode,
    *,
    risk: float = 0,
    length: float = 100,
) -> TopologyEdge:
    return TopologyEdge(
        id=edge_id,
        physical_segment_id=segment,
        from_node=start.id,
        to_node=end.id,
        length_m=length,
        speed_kph=30,
        speed_source="test",
        name=segment,
        highway_class="residential",
        geometry=(start.point, end.point),
        flood_risk={"NOW": risk},
    )


def _verified_closure(segment: str, *, expired: bool = False) -> EvidenceRecord:
    now = datetime.now(tz=UTC)
    return EvidenceRecord(
        id=f"evidence-{segment}",
        source_type=RoadEvidenceSource.MUNICIPALITY_REPORT,
        physical_segment_id=segment,
        condition=RoadCondition.IMPASSABLE,
        confidence=1,
        status=EvidenceStatus.VERIFIED,
        observed_at=now - timedelta(minutes=5),
        expires_at=now - timedelta(seconds=1) if expired else now + timedelta(hours=1),
        provenance={"source": "test"},
    )


@pytest.mark.asyncio
async def test_connected_route_distance_and_geometry_are_continuous() -> None:
    nodes, edges = build_demo_topology()
    route = await InMemoryRoutingEngine(nodes, edges).calculate_route(
        DEMO_LOCATIONS["Kalanki"],
        DEMO_LOCATIONS["Thapathali"],
        mode=RoutingMode.FASTEST,
        frame="NOW",
        evidence=[],
    )
    assert route.distance_m == pytest.approx(sum(edge.length_m for edge in route.edges))
    assert len(route.coordinates) == len(route.edges) + 1
    assert all(
        route.edges[index].to_node == route.edges[index + 1].from_node
        for index in range(len(route.edges) - 1)
    )


@pytest.mark.asyncio
async def test_fastest_and_safest_optimize_different_costs() -> None:
    nodes, edges = build_demo_topology()
    engine = InMemoryRoutingEngine(nodes, edges)
    fastest = await engine.calculate_route(
        DEMO_LOCATIONS["Kalanki"],
        DEMO_LOCATIONS["Thapathali"],
        mode=RoutingMode.FASTEST,
        frame="NOW",
        evidence=[],
    )
    safest = await engine.calculate_route(
        DEMO_LOCATIONS["Kalanki"],
        DEMO_LOCATIONS["Thapathali"],
        mode=RoutingMode.SAFEST,
        frame="NOW",
        evidence=[],
    )
    assert "balkhu-bridge" in {edge.physical_segment_id for edge in fastest.edges}
    assert "balkhu-bridge" not in {edge.physical_segment_id for edge in safest.edges}
    assert fastest.duration_seconds < safest.duration_seconds
    assert safest.risk_score is not None and fastest.risk_score is not None
    assert safest.risk_score < fastest.risk_score


@pytest.mark.asyncio
async def test_one_way_direction_is_respected() -> None:
    a = TopologyNode("a", RoutePoint(27.70, 85.30))
    b = TopologyNode("b", RoutePoint(27.70, 85.301))
    c = TopologyNode("c", RoutePoint(27.70, 85.302))
    d = TopologyNode("d", RoutePoint(27.701, 85.30))
    engine = InMemoryRoutingEngine(
        [a, b, c, d], [_edge("ab", "ab", a, b), _edge("bc", "bc", b, c), _edge("da", "da", d, a)]
    )
    with pytest.raises(RoutingError) as error:
        await engine.calculate_route(
            b.point, a.point, mode=RoutingMode.FASTEST, frame="NOW", evidence=[]
        )
    assert error.value.code == "NO_ROUTE"


@pytest.mark.asyncio
async def test_physical_closure_blocks_forward_reverse_and_reopens_after_expiry() -> None:
    nodes, edges = build_demo_topology()
    engine = InMemoryRoutingEngine(nodes, edges)
    closed = await engine.calculate_route(
        DEMO_LOCATIONS["Kalanki"],
        DEMO_LOCATIONS["Thapathali"],
        mode=RoutingMode.FASTEST,
        frame="NOW",
        evidence=[_verified_closure("balkhu-bridge")],
    )
    reopened = await engine.calculate_route(
        DEMO_LOCATIONS["Kalanki"],
        DEMO_LOCATIONS["Thapathali"],
        mode=RoutingMode.FASTEST,
        frame="NOW",
        evidence=[_verified_closure("balkhu-bridge", expired=True)],
    )
    assert "balkhu-bridge" not in {edge.physical_segment_id for edge in closed.edges}
    assert "balkhu-bridge" in {edge.physical_segment_id for edge in reopened.edges}


def _safety_graph(with_alternative: bool) -> tuple[InMemoryRoutingEngine, EvidenceRecord]:
    """a-b-d is the direct road; c-e is a closed road 11 m beside it (not on top of it)."""
    a = TopologyNode("a", RoutePoint(27.7000, 85.3000))
    b = TopologyNode("b", RoutePoint(27.7000, 85.3010))
    d = TopologyNode("d", RoutePoint(27.7000, 85.3020))
    c = TopologyNode("c", RoutePoint(27.7001, 85.3011))
    e = TopologyNode("e", RoutePoint(27.7001, 85.3015))
    f = TopologyNode("f", RoutePoint(27.7010, 85.3010))
    edges = [
        _edge("ab", "ab", a, b),
        _edge("bd", "bd", b, d),
        _edge("ce", "hazard", c, e),
        _edge("ec", "hazard", e, c),
    ]
    if with_alternative:
        edges.extend([_edge("af", "af", a, f, length=170), _edge("fd", "fd", f, d, length=170)])
    return InMemoryRoutingEngine([a, b, c, d, e, f], edges), _verified_closure("hazard")


@pytest.mark.asyncio
async def test_road_merely_near_a_closure_stays_usable() -> None:
    engine, closure = _safety_graph(True)
    route = await engine.calculate_route(
        RoutePoint(27.7000, 85.3000),
        RoutePoint(27.7000, 85.3020),
        mode=RoutingMode.SAFEST,
        frame="NOW",
        evidence=[closure],
    )
    assert [edge.id for edge in route.edges] == ["ab", "bd"]


@pytest.mark.asyncio
async def test_no_safe_route_when_every_path_is_closed() -> None:
    a = TopologyNode("a", RoutePoint(27.7000, 85.3000))
    b = TopologyNode("b", RoutePoint(27.7000, 85.3010))
    d = TopologyNode("d", RoutePoint(27.7000, 85.3020))
    g = TopologyNode("g", RoutePoint(27.7000, 85.3030))
    engine = InMemoryRoutingEngine(
        [a, b, d, g], [_edge("ab", "ab", a, b), _edge("bd", "bd", b, d), _edge("dg", "dg", d, g)]
    )
    with pytest.raises(RoutingError) as error:
        await engine.calculate_route(
            RoutePoint(27.7000, 85.3000),
            RoutePoint(27.7000, 85.3030),
            mode=RoutingMode.SAFEST,
            frame="NOW",
            evidence=[_verified_closure("bd")],
        )
    assert error.value.code == "NO_SAFE_ROUTE"
    # The closure ends in an hour, so the error says when a route opens.
    assert "retry_after" in error.value.details


@pytest.mark.asyncio
async def test_destination_on_a_closed_road_is_reported_not_moved() -> None:
    engine, _ = _safety_graph(False)
    with pytest.raises(RoutingError) as error:
        await engine.calculate_route(
            RoutePoint(27.7000, 85.3000),
            RoutePoint(27.7000, 85.3020),
            mode=RoutingMode.SAFEST,
            frame="NOW",
            evidence=[_verified_closure("bd")],
        )
    assert error.value.code == "DESTINATION_ON_CLOSED_ROAD"


def test_snapping_uses_road_lines_and_rejects_excessive_distance() -> None:
    a = TopologyNode("a", RoutePoint(27.70, 85.30))
    b = TopologyNode("b", RoutePoint(27.70, 85.301))
    isolated = TopologyNode("isolated", RoutePoint(27.70001, 85.30001))
    engine = InMemoryRoutingEngine(
        [a, b, isolated], [_edge("ab", "ab", a, b), _edge("ba", "ab", b, a)]
    )
    snapped = engine.network.snap(isolated.point, Vehicle.CAR, set())
    assert engine.network.stretches[snapped.stretch].id == "ab"
    assert snapped.distance_m < 2
    with pytest.raises(RoutingError) as error:
        engine.network.snap(RoutePoint(28.0, 86.0), Vehicle.CAR, set())
    assert error.value.code == "SNAP_DISTANCE_EXCEEDED"


def test_risk_weights_renormalize_when_factors_are_missing() -> None:
    score = calculate_risk(
        {
            "rainfall": 0.8,
            "station_signal": None,
            "river_proximity": None,
            "static_susceptibility": 0.2,
        }
    )
    assert sum(score.contributions.values()) == pytest.approx(score.score)
    assert set(score.contributions) == {"rainfall", "static_susceptibility"}
