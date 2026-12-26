"""A closure covers only the part of the road the official chose.

The map is a straight main road with side roads (junctions) every 98 m and a longer
parallel road, built from the same OSM parser and router as the real map.
"""

from __future__ import annotations

import io
import math
from datetime import UTC, datetime, timedelta

import pytest

from app.domain.enums import (
    RoadUpdateCause,
    RoadUpdateDirection,
    RoadUpdateKind,
    RoutingMode,
    Vehicle,
)
from app.routing.conditions import ALL_VEHICLES, ConditionSource, RoadConditions, StretchEffect
from app.routing.importer import network_from_extract
from app.routing.network import RoadNetwork, RoutingError
from app.routing.osm_network import parse_osm_xml
from app.routing.road_updates import (
    LONG_CLOSURE_M,
    Draft,
    RoadUpdateError,
    Segment,
    describe_selection,
    fits_current_map,
    selected_length_m,
    validate,
)
from app.routing.types import RoutePoint

LAT = 27.700
LON0 = 85.300
DEG = 0.001  # about 98.4 m of longitude here


def _osm() -> io.BytesIO:
    nodes = {i: (LON0 + (i - 1) * DEG, LAT) for i in range(1, 6)}  # main road, nodes 1..5
    for k, i in enumerate((2, 3, 4), start=12):  # a side road north at nodes 2, 3, 4
        nodes[k] = (LON0 + (i - 1) * DEG, LAT + 0.0005)
    nodes[20] = (LON0, LAT + 0.002)  # the longer road round the north
    nodes[21] = (LON0 + 4 * DEG, LAT + 0.002)
    parts = ['<?xml version="1.0"?><osm version="0.6">']
    parts += [f'<node id="{i}" lat="{lat}" lon="{lon}"/>' for i, (lon, lat) in nodes.items()]
    ways = [
        (10, [1, 2, 3, 4, 5], {"highway": "residential", "name": "Main Marg"}),
        (11, [2, 12], {"highway": "residential", "name": "Side One"}),
        (12, [3, 13], {"highway": "residential", "name": "Side Two"}),
        (13, [4, 14], {"highway": "residential", "name": "Side Three"}),
        (14, [1, 20, 21, 5], {"highway": "residential", "name": "Ring Road"}),
    ]
    for way_id, refs, tags in ways:
        parts.append(f'<way id="{way_id}">')
        parts += [f'<nd ref="{ref}"/>' for ref in refs]
        parts += [f'<tag k="{k}" v="{v}"/>' for k, v in tags.items()]
        parts.append("</way>")
    parts.append("</osm>")
    return io.BytesIO("".join(parts).encode())


@pytest.fixture(scope="module")
def network() -> RoadNetwork:
    return network_from_extract(parse_osm_xml(_osm()))


def at(lon: float, lat: float = LAT) -> RoutePoint:
    return RoutePoint(latitude=lat, longitude=lon)


def _span_effect(network: RoadNetwork, stretch_id: str, low: float, high: float) -> StretchEffect:
    return StretchEffect(
        stretch_id=stretch_id,
        direction=RoadUpdateDirection.BOTH,
        starts_at=datetime.now(tz=UTC) - timedelta(hours=1),
        ends_at=None,
        blocked=ALL_VEHICLES,
        source=ConditionSource.OFFICIAL,
        kind="CLOSED",
        road_name="Main Marg",
        span=(low, high),
    )


def test_twenty_metres_in_the_middle_of_one_stretch(network: RoadNetwork) -> None:
    found = network.select_span(at(LON0 + 1.40 * DEG), at(LON0 + 1.60 * DEG))
    assert len(found["segments"]) == 1
    seg = found["segments"][0]
    assert seg["name"] == "Main Marg"
    assert seg["length_m"] == pytest.approx(19.7, abs=1.0)
    assert 0 < seg["from_m"] < seg["to_m"] < seg["stretch_length_m"]  # not snapped to a junction
    coords = seg["geometry"]["coordinates"]
    assert coords[0][0] == pytest.approx(LON0 + 1.40 * DEG, abs=2e-6)  # within 0.2 m
    assert coords[-1][0] == pytest.approx(LON0 + 1.60 * DEG, abs=2e-6)


def test_one_fifty_metres_across_two_junctions(network: RoadNetwork) -> None:
    found = network.select_span(at(LON0 + 0.70 * DEG), at(LON0 + 2.25 * DEG))
    lengths = [s["length_m"] for s in found["segments"]]
    assert [s["name"] for s in found["segments"]] == ["Main Marg"] * 3  # across nodes 2 and 3
    assert found["length_m"] == pytest.approx(152.5, abs=2.0)
    assert lengths[1] == pytest.approx(98.4, abs=1.0)  # the middle stretch is whole
    # the two ends are partial stretches, exactly where the clicks were
    assert found["segments"][0]["to_m"] == found["segments"][0]["stretch_length_m"]
    assert found["segments"][2]["from_m"] == 0.0


def test_two_points_that_can_join_two_ways_offer_both(network: RoadNetwork) -> None:
    found = network.select_span(at(LON0 + 0.5 * DEG), at(LON0 + 3.5 * DEG))
    assert len(found["alternatives"]) >= 2
    main, other = found["alternatives"][0], found["alternatives"][1]
    assert main["roads"] == ["Main Marg"] and "Ring Road" in other["roads"]
    around = network.select_span(at(LON0 + 0.5 * DEG), at(LON0 + 3.5 * DEG), alternative=1)
    assert any(s["name"] == "Ring Road" for s in around["segments"])


def test_a_click_off_the_road_is_refused(network: RoadNetwork) -> None:
    with pytest.raises(RoutingError) as error:
        network.select_span(at(LON0 + 1.5 * DEG, LAT + 0.00045), at(LON0 + 2.5 * DEG))
    assert error.value.code == "OFF_ROAD"


def test_the_closed_part_blocks_but_the_open_part_stays_reachable(network: RoadNetwork) -> None:
    middle = network.select_span(at(LON0 + 1.40 * DEG), at(LON0 + 1.60 * DEG))["segments"][0]
    board = RoadConditions(
        network, [_span_effect(network, middle["stretch_id"], middle["from_m"], middle["to_m"])]
    )
    west, east = at(LON0 + 0.2 * DEG), at(LON0 + 3.8 * DEG)
    route = network.route(
        west, east, vehicle=Vehicle.CAR, mode=RoutingMode.FASTEST, conditions=board
    )
    names = [edge.name for edge in route.edges]
    assert "Ring Road" in names  # the straight road is cut, so the long way round is used
    # a destination on the open part of the same stretch is reachable
    near_end = network.route(
        west, at(LON0 + 1.15 * DEG), vehicle=Vehicle.CAR, mode=RoutingMode.FASTEST, conditions=board
    )
    assert near_end.distance_m < 150  # straight there, not round the ring
    far_end = network.route(
        west, at(LON0 + 1.85 * DEG), vehicle=Vehicle.CAR, mode=RoutingMode.FASTEST, conditions=board
    )
    assert far_end.distance_m > 500  # the other end is reached from the other side
    # a destination inside the closed part is refused
    with pytest.raises(RoutingError) as error:
        network.route(
            west,
            at(LON0 + 1.5 * DEG),
            vehicle=Vehicle.CAR,
            mode=RoutingMode.FASTEST,
            conditions=board,
        )
    assert "CLOSED" in error.value.code


def test_a_whole_closure_still_blocks_the_whole_stretch(network: RoadNetwork) -> None:
    middle = network.select_span(at(LON0 + 1.40 * DEG), at(LON0 + 1.60 * DEG))["segments"][0]
    effect = _span_effect(network, middle["stretch_id"], 0.0, 1.0)
    whole = StretchEffect(**{**effect.__dict__, "span": None})
    board = RoadConditions(network, [whole])
    with pytest.raises(RoutingError):
        network.route(
            at(LON0 + 0.2 * DEG),
            at(LON0 + 1.15 * DEG),
            vehicle=Vehicle.CAR,
            mode=RoutingMode.FASTEST,
            conditions=board,
        )


def test_reopening_brings_the_route_back(network: RoadNetwork) -> None:
    middle = network.select_span(at(LON0 + 1.40 * DEG), at(LON0 + 1.60 * DEG))["segments"][0]
    effect = _span_effect(network, middle["stretch_id"], middle["from_m"], middle["to_m"])
    ended = StretchEffect(
        **{**effect.__dict__, "ends_at": datetime.now(tz=UTC) - timedelta(minutes=1)}
    )
    board = RoadConditions(network, [ended])
    route = network.route(
        at(LON0 + 0.2 * DEG),
        at(LON0 + 3.8 * DEG),
        vehicle=Vehicle.CAR,
        mode=RoutingMode.FASTEST,
        conditions=board,
    )
    assert "Ring Road" not in [edge.name for edge in route.edges]
    assert math.isclose(route.distance_m, 354, rel_tol=0.1)


def test_saved_geometry_is_only_the_selected_part(network: RoadNetwork) -> None:
    found = network.select_span(at(LON0 + 1.40 * DEG), at(LON0 + 1.60 * DEG))["segments"][0]
    segment = Segment(found["stretch_id"], RoadUpdateDirection.BOTH, found["from_m"], found["to_m"])
    _, geometry = describe_selection(network, [segment])
    line = geometry["coordinates"][0]
    assert line[0][0] == pytest.approx(LON0 + 1.40 * DEG, abs=2e-6)
    assert line[-1][0] == pytest.approx(LON0 + 1.60 * DEG, abs=2e-6)
    assert segment.as_json() == {
        "stretch_id": found["stretch_id"],
        "direction": "BOTH",
        "from_m": round(found["from_m"], 2),
        "to_m": round(found["to_m"], 2),
    }


def _draft(network: RoadNetwork, low: float | None, high: float | None, **kw: object) -> Draft:
    sid = (
        network.stretches[network.stretch_index_for(at(LON0 + 1.5 * DEG))].id
        if hasattr(network, "stretch_index_for")
        else next(
            s.id
            for s in network.stretches
            if network.road_name(network.stretch_index[s.id]) == "Main Marg"
        )
    )
    return Draft(
        kind=RoadUpdateKind.CLOSED,
        cause=RoadUpdateCause.CONSTRUCTION,
        segments=[Segment(sid, RoadUpdateDirection.BOTH, low, high)],
        **kw,  # type: ignore[arg-type]
    )


def test_validation_of_the_selected_part(network: RoadNetwork) -> None:
    now = datetime.now(tz=UTC)
    with pytest.raises(RoadUpdateError, match="too short"):
        validate(_draft(network, 10.0, 10.2), network, now, creating=True)
    with pytest.raises(RoadUpdateError, match="both a start and an end"):
        validate(_draft(network, 10.0, None), network, now, creating=True)
    with pytest.raises(RoadUpdateError, match="outside the road"):
        validate(_draft(network, 10.0, 5000.0), network, now, creating=True)
    ok = validate(_draft(network, 10.0, 30.0), network, now, creating=True)
    assert ok.segments[0].span == (10.0, 30.0)


def test_a_selection_over_one_kilometre_needs_a_second_confirmation(network: RoadNetwork) -> None:
    now = datetime.now(tz=UTC)
    segments = [
        Segment(s.id, RoadUpdateDirection.BOTH) for s in network.stretches if s.length_m > 0
    ] * 1
    seen: set[str] = set()
    segments = [s for s in segments if not (s.stretch_id in seen or seen.add(s.stretch_id))]
    assert selected_length_m(segments, network) > LONG_CLOSURE_M
    draft = Draft(RoadUpdateKind.CLOSED, RoadUpdateCause.CONSTRUCTION, segments)
    with pytest.raises(RoadUpdateError) as error:
        validate(draft, network, now, creating=True)
    assert error.value.code == "LONG_CLOSURE_NEEDS_CONFIRMATION"
    draft.confirm_long = True
    assert validate(draft, network, now, creating=True).segments


def _update(sid: str, span: tuple[float, float] | None, *, end: datetime | None = None) -> object:
    import uuid

    from app.routing.road_updates import OfficialUpdate

    now = datetime.now(tz=UTC)
    return OfficialUpdate(
        id=uuid.uuid4(),
        municipality_id=uuid.uuid4(),
        kind=RoadUpdateKind.CLOSED,
        cause=RoadUpdateCause.CONSTRUCTION,
        segments=(Segment(sid, RoadUpdateDirection.BOTH, *(span or (None, None))),),
        allowed_vehicles=frozenset(),
        slowdown_factor=None,
        starts_at=now - timedelta(hours=1),
        expected_end_at=end,
        ended_at=None,
        note=None,
        road_names=("Main Marg",),
        geometry={},
        created_by=uuid.uuid4(),
        updated_by=uuid.uuid4(),
        created_at=now,
        updated_at=now,
        version=1,
    )


def test_overlapping_updates_on_the_same_road_are_refused_but_neighbours_are_fine() -> None:
    from app.routing.road_updates import RoadUpdateStore, find_overlap

    store = RoadUpdateStore.from_factory(None)  # type: ignore[arg-type]
    existing = _update("s1", (10.0, 40.0))
    store.updates[existing.id] = existing  # type: ignore[attr-defined]
    now = datetime.now(tz=UTC)

    def draft(span: tuple[float, float] | None) -> Draft:
        return Draft(
            RoadUpdateKind.CLOSED,
            RoadUpdateCause.CONSTRUCTION,
            [Segment("s1", RoadUpdateDirection.BOTH, *(span or (None, None)))],
            starts_at=now,
        )

    others = list(store.updates.values())
    for clash in ((30.0, 60.0), (0.0, 20.0), (12.0, 15.0), None):
        assert find_overlap(draft(clash), others, None, now) is existing
    assert find_overlap(draft((40.0, 70.0)), others, None, now) is None  # next to it
    assert find_overlap(draft((50.0, 80.0)), others, None, now) is None
    assert find_overlap(draft((10.0, 40.0)), others, existing.id, now) is None  # itself


def test_a_typed_length_cuts_the_selection_back_or_carries_it_on_along_the_road(
    network: RoadNetwork,
) -> None:
    start, end = at(LON0 + 0.70 * DEG), at(LON0 + 2.25 * DEG)  # 152 m, two junctions
    shorter = network.select_span(start, end, length_m=100.0)
    assert shorter["length_m"] == pytest.approx(100.0, abs=0.6)
    assert shorter["start_point"]["lon"] == pytest.approx(LON0 + 0.70 * DEG, abs=2e-6)
    longer = network.select_span(at(LON0 + 1.40 * DEG), at(LON0 + 1.60 * DEG), length_m=130.0)
    assert longer["length_m"] == pytest.approx(130.0, abs=0.6)
    assert [s["name"] for s in longer["segments"]] == [
        "Main Marg",
        "Main Marg",
    ]  # on past a junction
    assert longer["end_point"]["lon"] > LON0 + 2.0 * DEG
    # at the end of the road it stops rather than inventing road
    capped = network.select_span(at(LON0 + 3.5 * DEG), at(LON0 + 3.9 * DEG), length_m=5000.0)
    assert capped["length_m"] < 5000.0


def test_a_part_closure_past_the_end_of_a_reimported_road_is_flagged(
    network: RoadNetwork,
) -> None:
    stretch = network.stretches[0]
    length = stretch.length_m
    fits = Segment(stretch.id, RoadUpdateDirection.BOTH, 0.0, length)
    past = Segment(stretch.id, RoadUpdateDirection.BOTH, length - 5.0, length + 20.0)
    whole = Segment(stretch.id, RoadUpdateDirection.BOTH)
    assert fits_current_map([fits, whole], network)
    assert not fits_current_map([past], network)
    assert not fits_current_map([Segment("gone", RoadUpdateDirection.BOTH)], network)
