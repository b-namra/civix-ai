# ruff: noqa: F811  (the `world` fixture is imported from the road-update tests)
"""A point in a gap between ward outlines takes its municipality's nearest ward within
300 m; every incident saves its ward, kept current, and ward-limited staff see them."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import Point
from sqlalchemy import select, text

from app.boundaries.incident_wards import refresh_incident_wards
from app.boundaries.loader import geojson_areas, load
from app.domain.core_models import Ward
from app.domain.models import Incident, Observation
from app.places.describe import describe_points
from tests.integration.test_road_updates_api import World, world  # noqa: F401
from tests.integration.test_staff_ward_scope import (
    IN_WARD_1,
    IN_WARD_2,
    _incident_at,
    _ward_staff,
)
from tests.integration.test_valley_placement import _code, _load_valley, _report
from tests.unit.test_osm_geojson_boundaries import _feature

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(60)]

# Municipality "A" spans 85.30-85.34; its wards 1 and 2 cover only 85.30-85.32.
NEAR_WARD_1 = (85.3215, 27.71)  # about 150 m east of ward 1, in A's gap
FAR_IN_GAP = (85.335, 27.71)  # about 1.5 km from any ward of A
NEAR_B_ONLY = (85.3385, 27.71)  # in A's gap, about 150 m from a ward of B


async def _neighbour(world: World) -> None:
    """Municipality "B" east of A, with a ward on its west edge."""
    await world.municipality("B")
    body = {
        "type": "FeatureCollection",
        "features": [
            _feature({"name": "B", "admin_level": 7}, 85.34, 27.70, 0.04),
            _feature(
                {"name": "B-01", "admin_level": 9, "ward": 1, "parent_municipality": "B"},
                85.34,
                27.70,
                0.02,
            ),
        ],
    }
    async with world.factory() as db:
        await load(db, geojson_areas(body, "test"), source_version="test")
        await db.commit()


async def _ward(world: World, name: str, code: str) -> uuid.UUID:
    async with world.factory() as db:
        return (
            await db.execute(
                select(Ward.id).where(
                    Ward.municipality_id == await world.municipality(name), Ward.code == code
                )
            )
        ).scalar_one()


async def _saved(world: World, incident_id: str) -> tuple[uuid.UUID | None, str | None]:
    async with world.factory() as db:
        row = await db.get(Incident, uuid.UUID(incident_id))
        assert row is not None
        return row.ward_id, row.ward_assignment


async def test_reports_in_a_gap_take_the_nearest_ward_of_their_own_municipality(
    world: World,
) -> None:
    await _load_valley(world)
    await _neighbour(world)
    near = await _report(world, *NEAR_WARD_1)
    assert near.status_code == 202, near.text
    assert near.json()["placement"] == {
        "status": "NEAREST_WARD",
        "municipality_code": await _code(world, "A"),
        "ward": "1",
    }
    async with world.factory() as db:
        report = await db.get(Observation, uuid.UUID(near.json()["observation_id"]))
        assert report is not None and report.provenance["ward"] == "nearest"

    for where in (FAR_IN_GAP, NEAR_B_ONLY):  # too far, or only near another municipality's
        gap = await _report(world, *where)
        assert gap.status_code == 202, gap.text
        assert gap.json()["placement"]["status"] == "WARD_UNKNOWN"
        assert gap.json()["placement"]["ward"] is None

    inside = await _report(world, *IN_WARD_1)
    assert inside.json()["placement"]["status"] == "IN_WARD"

    async with world.factory() as db:
        found = await describe_points(
            db, [(NEAR_WARD_1[1], NEAR_WARD_1[0]), (IN_WARD_2[1], IN_WARD_2[0])]
        )
    assert found[0].ward is not None and found[0].ward["assigned"] == "NEAREST"
    assert found[1].ward is not None and found[1].ward["assigned"] == "IN_WARD"


async def test_incidents_save_their_ward_and_keep_it_current(world: World) -> None:
    await _load_valley(world)
    await _neighbour(world)
    ward_1, ward_2 = await _ward(world, "A", "1"), await _ward(world, "A", "2")

    inside = await _incident_at(world, IN_WARD_1)
    assert await _saved(world, inside) == (ward_1, "IN_WARD")
    gap = await _incident_at(world, NEAR_WARD_1)
    assert await _saved(world, gap) == (ward_1, "NEAREST")
    assert await _saved(world, await _incident_at(world, FAR_IN_GAP)) == (None, None)
    assert await _saved(world, await _incident_at(world, NEAR_B_ONLY)) == (None, None)

    async with world.factory() as db:  # moved into ward 2, then far into the gap
        row = await db.get(Incident, uuid.UUID(gap))
        assert row is not None and row.ward_id == ward_1  # read back on insert
        row.location = from_shape(Point(*IN_WARD_2), srid=4326)
        await db.commit()
    assert await _saved(world, gap) == (ward_2, "IN_WARD")
    async with world.factory() as db:
        row = await db.get(Incident, uuid.UUID(gap))
        assert row is not None
        row.location = from_shape(Point(*FAR_IN_GAP), srid=4326)
        await db.commit()
    assert await _saved(world, gap) == (None, None)
    async with world.factory() as db:  # an unrelated change leaves the ward alone
        row = await db.get(Incident, uuid.UUID(inside))
        assert row is not None
        row.severity_score = 0.9
        await db.commit()
    assert await _saved(world, inside) == (ward_1, "IN_WARD")


async def test_filling_in_existing_incidents_is_repeatable(world: World) -> None:
    await _load_valley(world)
    ward_1 = await _ward(world, "A", "1")
    ids = [await _incident_at(world, where) for where in (IN_WARD_1, NEAR_WARD_1, FAR_IN_GAP)]
    async with world.factory() as db:  # as incidents saved before the migration
        await db.execute(
            text(
                "UPDATE incidents SET ward_id = NULL, ward_assignment = NULL WHERE id = ANY(:ids)"
            ),
            {"ids": [uuid.UUID(i) for i in ids]},
        )
        await db.commit()
    async with world.factory() as db:
        first = await refresh_incident_wards(db)
        await db.commit()
    assert first >= 2  # the two that have a ward (other tests' incidents may count too)
    assert await _saved(world, ids[0]) == (ward_1, "IN_WARD")
    assert await _saved(world, ids[1]) == (ward_1, "NEAREST")
    assert await _saved(world, ids[2]) == (None, None)
    async with world.factory() as db:
        assert await refresh_incident_wards(db) == 0  # nothing left to change


async def test_ward_staff_see_every_incident_of_their_wards(world: World) -> None:
    await _load_valley(world)
    one = await _incident_at(world, IN_WARD_1)
    gap = await _incident_at(world, NEAR_WARD_1)
    two = await _incident_at(world, IN_WARD_2)
    ward_1 = await _ward_staff(world, "1")

    def ids(body: Any) -> set[str]:
        items = body["items"] if isinstance(body, dict) else body
        return {str(item.get("id") or item.get("incident_id")) for item in items}

    queue = await world.client.get("/api/v1/staff/queue", headers=ward_1)
    assert queue.status_code == 200, queue.text
    assert {one, gap} <= ids(queue.json()) and two not in ids(queue.json())
    assigned = {i["id"]: i["ward"]["assigned"] for i in queue.json()["items"]}
    assert (assigned[one], assigned[gap]) == ("IN_WARD", "NEAREST")
    by_ward = await world.client.get("/api/v1/staff/queue?ward=1", headers=ward_1)
    assert {one, gap} <= ids(by_ward.json())
    listed = await world.client.get("/api/v1/incidents", headers=ward_1)
    assert {one, gap} <= ids(listed.json()) and two not in ids(listed.json())
    opened = await world.client.get(f"/api/v1/incidents/{gap}/inspector", headers=ward_1)
    assert opened.status_code == 200, opened.text
    board = (await world.client.get("/api/v1/public/wards/scoreboard")).json()["wards"]
    code = await _code(world, "A")
    counts = {w["ward_code"]: w["open_issues"] for w in board if w["municipality_code"] == code}
    assert counts["1"] == 2 and counts["2"] == 1  # the gap incident counts for ward 1

    report = await _report(world, *NEAR_WARD_1)
    assert report.status_code == 202, report.text
    raw = await world.client.get("/api/v1/observations", headers=ward_1)
    assert raw.status_code == 200, raw.text
    assert report.json()["observation_id"] in {r["id"] for r in raw.json()}
