"""Review fixes on road control: ward limits on every change, and one update per road at a time."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.domain.enums import UserRole
from app.domain.models import RoadUpdate
from app.routing.road_updates import RoadUpdateError, _check_wards
from app.security.rbac import Principal
from tests.integration.test_road_updates_api import World, _closure, world  # noqa: F401
from tests.integration.test_staff_ward_scope import _ward_staff
from tests.integration.test_valley_placement import _load_valley
from tests.unit.test_road_network import _main

pytestmark = pytest.mark.asyncio
URL = "/api/v1/official/road-updates"


async def test_ward_staff_cant_end_or_extend_a_closure_outside_their_wards(
    world: World,  # noqa: F811
) -> None:
    await _load_valley(world)
    _, _, bc, _ = _main()  # in ward 1
    officer = await world.token(UserRole.MUNICIPAL_SUPERVISOR)
    created = await world.client.post(URL, json=_closure(bc), headers=officer)
    assert created.status_code == 201, created.text
    update = created.json()
    other_ward = await _ward_staff(world, "2")

    later = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    extended = await world.client.post(
        f"{URL}/{update['id']}/extend",
        json={"version": update["version"], "expected_end_at": later},
        headers=other_ward,
    )
    assert extended.status_code == 403, extended.text
    assert extended.json()["detail"]["code"] == "OUTSIDE_WARDS"
    ended = await world.client.post(
        f"{URL}/{update['id']}/end", json={"version": update["version"]}, headers=other_ward
    )
    assert ended.status_code == 403, ended.text
    # the closure is untouched
    async with world.factory() as db:
        row = await db.get(RoadUpdate, uuid.UUID(update["id"]))
        assert row is not None and row.ended_at is None and row.version == update["version"]

    own_ward = await _ward_staff(world, "1")
    ended = await world.client.post(
        f"{URL}/{update['id']}/end", json={"version": update["version"]}, headers=own_ward
    )
    assert ended.status_code == 200, ended.text


async def test_wards_that_no_longer_exist_cover_no_road(world: World) -> None:  # noqa: F811
    await _load_valley(world)
    gone = Principal(
        user_id=uuid.uuid4(),
        role=UserRole.MUNICIPAL_SUPERVISOR,
        municipality_id=await world.municipality("A"),
        ward_ids=frozenset({uuid.uuid4()}),
    )
    line = {"type": "MultiLineString", "coordinates": [[[85.302, 27.700], [85.304, 27.700]]]}
    async with world.factory() as db:
        with pytest.raises(RoadUpdateError) as error:
            await _check_wards(db, gone, line)
    assert error.value.code == "OUTSIDE_WARDS"


async def test_overlap_is_read_from_the_database_not_this_processs_copy(
    world: World,  # noqa: F811
) -> None:
    _, _, bc, _ = _main()
    officer = await world.token(UserRole.MUNICIPAL_OPERATOR)
    first = await world.client.post(URL, json=_closure(bc), headers=officer)
    assert first.status_code == 201, first.text
    # Another API process saved the first one: this process has not heard of it yet.
    store = world.service.updates
    store.updates.clear()  # type: ignore[attr-defined]
    second = await world.client.post(URL, json=_closure(bc), headers=officer)
    assert second.status_code == 409, second.text
    assert second.json()["detail"]["code"] == "OVERLAPS_EXISTING"
