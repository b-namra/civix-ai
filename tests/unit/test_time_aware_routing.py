"""Focused tests for time-aware conditions, official road updates and live rerouting.

They use the same tiny OSM fixture as the router tests: Main Road 1-2-3-4
with North Lane 2-5-6-3 as the only detour around the middle stretch.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.domain.enums import RoadUpdateDirection, RoutingMode, Vehicle
from app.infrastructure.config import settings
from app.routing.conditions import ALL_VEHICLES, ConditionSource, RoadConditions, StretchEffect
from app.routing.engine import NetworkRoutingEngine
from app.routing.network import RoadNetwork, RoutingError
from app.routing.service import RoutingService
from app.routing.types import CalculatedRoute
from tests.unit.test_road_network import MAIN_NODES, MAIN_WAYS, _main, _network, _pt, _segments

FROM, TO = _pt(85.3005), _pt(85.3055)


def _effect(
    stretch: str,
    start: datetime,
    end: datetime | None,
    *,
    blocked: frozenset[Vehicle] = ALL_VEHICLES,
    kind: str = "CLOSED",
    factor: float = 1.0,
    source: ConditionSource = ConditionSource.OFFICIAL,
    direction: RoadUpdateDirection = RoadUpdateDirection.BOTH,
) -> StretchEffect:
    return StretchEffect(
        stretch_id=stretch,
        direction=direction,
        starts_at=start,
        ends_at=end,
        blocked=blocked,
        source=source,
        time_factor=factor,
        kind=kind,
        cause="CONSTRUCTION",
        update_id=f"u-{stretch}-{start.timestamp()}",
        road_name="Main Road",
        blocks_overlaps=kind == "CLOSED",
    )


def _route(
    network: RoadNetwork,
    effects: list[StretchEffect],
    *,
    vehicle: Vehicle = Vehicle.CAR,
    depart: datetime | None = None,
) -> CalculatedRoute:
    return network.route(
        FROM,
        TO,
        vehicle=vehicle,
        mode=RoutingMode.FASTEST,
        conditions=RoadConditions(network, effects),
        depart_at=depart,
    )


def _entry_time(route: CalculatedRoute, stretch: str) -> float:
    for edge, start in zip(route.edges, route.edge_start_s, strict=True):
        if edge.physical_segment_id == stretch:
            return start
    raise AssertionError("stretch not on route")


def test_future_closure_only_blocks_trips_that_reach_the_road_while_it_is_closed() -> None:
    network, ab, bc, cd = _main()
    now = datetime.now(tz=UTC)
    reach_bc = _entry_time(_route(network, []), bc)  # about half a minute in

    starts_in_two_hours = _effect(bc, now + timedelta(hours=2), now + timedelta(hours=4))
    assert _segments(_route(network, [starts_in_two_hours])) == [ab, bc, cd]
    # The same closure matters to a trip that leaves in two hours.
    later = _route(network, [starts_in_two_hours], depart=now + timedelta(hours=2))
    assert bc not in _segments(later)

    starts_before_we_arrive = _effect(bc, now + timedelta(seconds=reach_bc - 10), None)
    assert bc not in _segments(_route(network, [starts_before_we_arrive]))

    ends_before_we_arrive = _effect(bc, now - timedelta(hours=1), now + timedelta(seconds=5))
    assert _segments(_route(network, [ends_before_we_arrive])) == [ab, bc, cd]

    starts_after_we_pass = _effect(bc, now + timedelta(seconds=reach_bc + 60), None)
    assert _segments(_route(network, [starts_after_we_pass])) == [ab, bc, cd]


def test_motorbike_only_road_blocks_cars_but_not_motorbikes() -> None:
    network, ab, bc, cd = _main()
    now = datetime.now(tz=UTC)
    bikes_only = _effect(
        bc,
        now - timedelta(minutes=1),
        now + timedelta(hours=1),
        blocked=ALL_VEHICLES - {Vehicle.MOTORCYCLE},
        kind="VEHICLE_RESTRICTION",
    )
    assert bc not in _segments(_route(network, [bikes_only], vehicle=Vehicle.CAR))
    assert bc in _segments(_route(network, [bikes_only], vehicle=Vehicle.MOTORCYCLE))


def test_one_way_update_closes_only_the_other_direction() -> None:
    network, ab, bc, cd = _main()
    now = datetime.now(tz=UTC)
    # Main Road's stored geometry runs west to east; keep eastbound open.
    eastbound_only = _effect(
        bc,
        now,
        None,
        blocked=frozenset({Vehicle.CAR, Vehicle.MOTORCYCLE}),
        kind="ONE_WAY",
        direction=RoadUpdateDirection.BACKWARD,
    )
    board = RoadConditions(network, [eastbound_only])
    east = network.route(FROM, TO, vehicle=Vehicle.CAR, mode=RoutingMode.FASTEST, conditions=board)
    west = network.route(TO, FROM, vehicle=Vehicle.CAR, mode=RoutingMode.FASTEST, conditions=board)
    walk = network.route(TO, FROM, vehicle=Vehicle.FOOT, mode=RoutingMode.FASTEST, conditions=board)
    assert bc in _segments(east)
    assert bc not in _segments(west)
    assert bc in _segments(walk)  # pedestrians may still walk both ways


def test_official_update_always_beats_an_ai_closure() -> None:
    network, ab, bc, cd = _main()
    now = datetime.now(tz=UTC)
    ai_closed = _effect(bc, now - timedelta(minutes=1), None, source=ConditionSource.AI_MODEL)
    official_slow = _effect(
        bc, now - timedelta(minutes=1), None, blocked=frozenset(), kind="SLOW", factor=1.5
    )
    assert bc not in _segments(_route(network, [ai_closed]))
    both = _route(network, [ai_closed, official_slow])
    assert bc in _segments(both)  # official says passable (slow), AI is ignored
    normal = _route(network, [])
    assert both.duration_seconds > normal.duration_seconds  # the slowdown is counted


def test_start_on_closed_road_is_reported_not_moved_and_no_route_suggests_waiting() -> None:
    network, ab, bc, cd = _main()
    now = datetime.now(tz=UTC)
    closed_ab = _effect(ab, now - timedelta(minutes=1), now + timedelta(minutes=30))
    with pytest.raises(RoutingError) as error:
        _route(network, [closed_ab])
    assert error.value.code == "ORIGIN_ON_CLOSED_ROAD"
    assert "Main Road" in str(error.value)

    north = next(s.id for s in network.stretches if s.id not in {ab, bc, cd})
    both_ways_cut = [
        _effect(bc, now - timedelta(minutes=1), now + timedelta(minutes=40)),
        _effect(north, now - timedelta(minutes=1), now + timedelta(minutes=20)),
    ]
    with pytest.raises(RoutingError) as error:
        _route(network, both_ways_cut)
    assert error.value.code == "NO_SAFE_ROUTE"
    retry = datetime.fromisoformat(error.value.details["retry_after"])
    assert now + timedelta(minutes=19) < retry < now + timedelta(minutes=21)


# ---------------------------------------------------------------------- live trips


class FakeUpdates:
    """Stands in for the database-backed store (that one is tested with PostGIS)."""

    def __init__(self) -> None:
        self.version = 0
        self.items: list[StretchEffect] = []

    async def ensure_fresh(self) -> None:
        return None

    def effects(self) -> list[StretchEffect]:
        return list(self.items)

    def subscribe(self, listener: object) -> None:
        return None

    def set(self, *effects: StretchEffect) -> None:
        self.items = list(effects)
        self.version += 1


def _service() -> tuple[RoutingService, FakeUpdates]:
    updates = FakeUpdates()
    network = _network(MAIN_NODES, MAIN_WAYS)
    return RoutingService(NetworkRoutingEngine(network), updates=updates), updates  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_active_trip_is_warned_when_road_ahead_closes_and_ignores_roads_behind() -> None:
    _, ab, bc, cd = _main()
    service, updates = _service()
    now = datetime.now(tz=UTC)

    route = await service.plan(FROM, TO, RoutingMode.FASTEST, vehicle=Vehicle.CAR)
    assert _segments(route) == [ab, bc, cd]
    trip = await service.live.open(route)
    trip = await service.live.check(trip)
    assert trip.state == "OK" and trip.proposal is None

    updates.set(_effect(bc, now, now + timedelta(hours=2)))
    trip = await service.live.check(trip)
    assert trip.state == "BLOCKED_AHEAD"
    proposal = trip.proposal
    assert proposal is not None and proposal.kind == "BLOCKED_AHEAD"
    assert proposal.blockage is not None and proposal.blockage.road == "Main Road"
    assert proposal.route is not None and bc not in _segments(proposal.route)
    assert proposal.new_eta is not None and proposal.old_eta is not None
    assert proposal.new_eta > proposal.old_eta  # the detour is longer
    # The old arrival time is the whole current route's, not just up to the closed road.
    assert proposal.old_remaining_s == pytest.approx(route.duration_seconds, abs=2)

    # Keeping the old route leaves it marked as blocked, never as usable.
    await service.live.keep(trip, proposal.id)
    trip = await service.live.check(trip)
    assert trip.state == "BLOCKED_AHEAD" and trip.proposal is None

    # A second traveller has already passed the closed stretch: no warning.
    updates.set()
    passed = await service.live.open(await service.plan(FROM, TO, RoutingMode.FASTEST))
    passed, _ = await service.live.report_position(passed, _pt(85.3050), datetime.now(tz=UTC))
    updates.set(_effect(bc, datetime.now(tz=UTC), None))
    passed = await service.live.check(passed)
    assert passed.state == "OK" and passed.proposal is None


@pytest.mark.asyncio
async def test_small_gains_are_ignored_and_large_ones_offered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, ab, bc, cd = _main()
    service, updates = _service()
    trip = await service.live.open(await service.plan(FROM, TO, RoutingMode.FASTEST))
    trip = await service.live.check(trip)
    slow = _effect(bc, datetime.now(tz=UTC), None, blocked=frozenset(), kind="SLOW", factor=10.0)
    updates.set(slow)
    monkeypatch.setattr(settings, "reroute_min_gain_seconds", 10_000.0)
    trip = await service.live.check(trip)
    assert trip.proposal is None and trip.state == "OK"

    monkeypatch.setattr(settings, "reroute_min_gain_seconds", 10.0)
    monkeypatch.setattr(settings, "reroute_min_gain_fraction", 0.05)
    updates.set(slow)  # new version, as if the update was edited
    trip = await service.live.check(trip)
    assert trip.proposal is not None and trip.proposal.kind == "FASTER_ROUTE"
    accepted = await service.live.accept(trip, trip.proposal.id)
    assert bc not in _segments(accepted.route)


@pytest.mark.asyncio
async def test_plan_and_reroute_always_agree() -> None:
    _, ab, bc, cd = _main()
    north = [s.id for s in _network(MAIN_NODES, MAIN_WAYS).stretches if s.id not in {ab, bc, cd}]
    now = datetime.now(tz=UTC)
    cases = [
        [],
        [_effect(bc, now, None)],
        [_effect(bc, now, None, blocked=ALL_VEHICLES - {Vehicle.MOTORCYCLE})],
        [_effect(bc, now + timedelta(hours=3), None)],
        [_effect(north[0], now, None)],
        [_effect(bc, now, None, source=ConditionSource.AI_MODEL)],
    ]
    for effects in cases:
        for vehicle in (Vehicle.CAR, Vehicle.MOTORCYCLE):
            service, updates = _service()
            before = await service.plan(FROM, TO, RoutingMode.FASTEST, vehicle=vehicle)
            updates.set(*effects)
            fresh = await service.plan(FROM, TO, RoutingMode.FASTEST, vehicle=vehicle)
            board = await service.conditions()
            depart = fresh.depart_at.timestamp()  # type: ignore[union-attr]
            for index, start in zip(fresh.edge_index, fresh.edge_start_s, strict=True):
                assert board.edge_condition(index, depart + start, vehicle).passable
            rerouted, affected, _ = await service.reroute(before.id)
            old_blocked = any(
                not board.edge_condition(index, depart + start, vehicle).passable
                for index, start in zip(before.edge_index, before.edge_start_s, strict=True)
            )
            assert affected == old_blocked
            assert _segments(rerouted) == _segments(fresh)
