"""Reports are placed by where they are: ward, ward unknown, or outside the service area."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import box
from sqlalchemy import select

from app.boundaries.loader import geojson_areas, load
from app.domain.core_models import Municipality, Ward
from app.domain.enums import UserRole
from app.domain.models import Observation
from tests.integration.test_road_updates_api import world  # noqa: F401
from tests.unit.test_osm_geojson_boundaries import _feature

pytestmark = pytest.mark.asyncio


async def _load_valley(world: Any) -> None:  # noqa: F811
    """Municipality "A" gets a boundary with wards 1 and 2 on its west half; the east is a gap."""
    await world.municipality("A")
    factory = world.factory
    async with factory() as db:
        municipality = (
            await db.execute(select(Municipality).where(Municipality.name == "A"))
        ).scalar_one()
        municipality.name_ne = "क नगरपालिका"
        await db.commit()
    body = {
        "type": "FeatureCollection",
        "features": [
            _feature({"name": "A", "admin_level": 7}, 85.30, 27.70, 0.04),
            _feature(
                {"name": "A-01", "admin_level": 9, "ward": 1, "parent_municipality": "A"},
                85.30,
                27.70,
                0.02,
            ),
            _feature(
                {"name": "A-02", "admin_level": 9, "ward": 2, "parent_municipality": "A"},
                85.30,
                27.72,
                0.02,
            ),
        ],
    }
    async with factory() as db:
        result = await load(db, geojson_areas(body, "test"), source_version="test")
        await db.commit()
    assert len(result.municipalities_updated) == 1 and result.wards_added == 2


async def _code(world: Any, name: str) -> str:  # noqa: F811
    async with world.factory() as db:
        row = await db.get(Municipality, await world.municipality(name))
        assert row is not None
        return row.code


async def _report(world: Any, lon: float, lat: float) -> Any:  # noqa: F811
    headers = await world.token(UserRole.CITIZEN, municipality="A")
    return await world.client.post(
        "/api/v1/observations",
        headers=headers,
        json={
            "latitude": lat,
            "longitude": lon,
            "category_suggested": "POTHOLE",
            "observed_at": "2026-12-23T10:00:00Z",
        },
    )


async def test_wards_get_nepali_names(world: Any) -> None:  # noqa: F811
    await _load_valley(world)
    async with world.factory() as db:
        names = dict(
            (await db.execute(select(Ward.code, Ward.name_ne).order_by(Ward.code))).tuples().all()
        )
    assert names["1"] == "क नगरपालिका वडा नं. १"


async def test_report_in_a_ward(world: Any) -> None:  # noqa: F811
    await _load_valley(world)
    response = await _report(world, 85.31, 27.71)
    assert response.status_code == 202, response.text
    assert response.json()["placement"] == {
        "status": "IN_WARD",
        "municipality_code": await _code(world, "A"),
        "ward": "1",
    }


async def test_report_in_a_ward_gap_falls_back_to_the_municipality(
    world: Any,  # noqa: F811
    caplog: pytest.LogCaptureFixture,
) -> None:
    await _load_valley(world)
    caplog.set_level("INFO", logger="app.boundaries.placement")
    response = await _report(world, 85.335, 27.71)  # inside A, east of both wards
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["placement"] == {
        "status": "WARD_UNKNOWN",
        "municipality_code": await _code(world, "A"),
        "ward": None,
    }
    assert "ward unknown" in caplog.text
    async with world.factory() as db:
        observation = await db.get(Observation, uuid.UUID(body["observation_id"]))
        assert observation is not None
        assert observation.provenance["ward"] == "unknown"


async def test_report_outside_every_municipality_is_refused(world: Any) -> None:  # noqa: F811
    await _load_valley(world)
    response = await _report(world, 85.45, 27.75)  # in the valley box, no municipality here
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "OUTSIDE_SERVICE_AREA"


async def test_report_outside_the_valley_box_is_refused(world: Any) -> None:  # noqa: F811
    await _load_valley(world)
    async with world.factory() as db:  # even inside a loaded boundary
        municipality = (
            await db.execute(select(Municipality).where(Municipality.name == "A"))
        ).scalar_one()
        municipality.boundary = from_shape(box(83.9, 27.6, 85.4, 28.3), srid=4326)
        await db.commit()
    response = await _report(world, 83.9856, 28.2096)  # Pokhara
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "OUTSIDE_SERVICE_AREA"


async def test_a_report_belongs_to_the_municipality_it_is_in(world: Any) -> None:  # noqa: F811
    await _load_valley(world)
    other = await world.municipality("B")
    async with world.factory() as db:
        row = await db.get(Municipality, other)
        assert row is not None
        row.boundary = from_shape(box(85.20, 27.60, 85.25, 27.65), srid=4326)
        await db.commit()
    response = await _report(world, 85.22, 27.62)  # a citizen of A reporting in B
    assert response.status_code == 202, response.text
    assert response.json()["placement"]["municipality_code"] == await _code(world, "B")
