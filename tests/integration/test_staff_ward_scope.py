"""A staff account limited to some wards sees and acts only inside them."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import Point
from sqlalchemy import select

from app.domain.core_models import StaffWard, User, Ward
from app.domain.enums import IncidentCategory, IncidentStatus, PublicVisibilityState, UserRole
from app.domain.models import Incident
from tests.integration.test_area_alerts import _body
from tests.integration.test_road_updates_api import World, world  # noqa: F401
from tests.integration.test_valley_placement import _code, _load_valley

pytestmark = pytest.mark.asyncio

IN_WARD_1 = (85.31, 27.71)
IN_WARD_2 = (85.31, 27.73)
NO_WARD = (85.335, 27.71)  # inside the municipality, in no loaded ward


async def _incident_at(world: World, where: tuple[float, float]) -> str:  # noqa: F811
    async with world.factory() as db:
        row = Incident(
            id=uuid.uuid4(),
            municipality_id=await world.municipality("A"),
            canonical_category=IncidentCategory.POTHOLE,
            location=from_shape(Point(*where), srid=4326),
            status=IncidentStatus.VERIFIED,
            severity_score=0.5,
            priority_score=0.5,
            first_seen_at=datetime.now(UTC) - timedelta(hours=1),
            public_visibility_status=PublicVisibilityState.VERIFIED_PUBLIC,
            observation_count=1,
        )
        db.add(row)
        await db.commit()
        return str(row.id)


async def _ward_staff(world: World, *codes: str) -> dict[str, str]:  # noqa: F811
    username = await world.official(UserRole.MUNICIPAL_SUPERVISOR)
    async with world.factory() as db:
        user = (
            await db.execute(select(User).where(User.external_subject == f"test:{username}"))
        ).scalar_one()
        user.ward_limited = True  # wards limit an account only when it is marked limited
        for code in codes:
            ward = (
                await db.execute(
                    select(Ward).where(
                        Ward.municipality_id == user.municipality_id, Ward.code == code
                    )
                )
            ).scalar_one()
            db.add(StaffWard(user_id=user.id, ward_id=ward.id))
        await db.commit()
    response = await world.login(username)
    assert response.status_code == 200, response.text
    assert response.json()["official"]["ward_codes"] == list(codes)
    return {"Authorization": f"Bearer {response.json()['token']}"}


async def _setup(world: World) -> tuple[str, str, str]:  # noqa: F811
    await _load_valley(world)
    return (
        await _incident_at(world, IN_WARD_1),
        await _incident_at(world, IN_WARD_2),
        await _incident_at(world, NO_WARD),
    )


def _ids(body: Any) -> set[str]:
    items = body["items"] if isinstance(body, dict) else body
    return {item["id"] for item in items}


async def test_ward_staff_see_only_their_ward(world: World) -> None:  # noqa: F811
    one, two, nowhere = await _setup(world)
    ward_1 = await _ward_staff(world, "1")
    everyone = await world.token(UserRole.MUNICIPAL_SUPERVISOR)

    queue = await world.client.get("/api/v1/staff/queue", headers=ward_1)
    assert queue.status_code == 200, queue.text
    assert _ids(queue.json()) == {one}
    listed = await world.client.get("/api/v1/incidents", headers=ward_1)
    assert _ids(listed.json()) == {one}
    mapped = await world.client.get("/api/v1/map/incidents", headers=ward_1)
    assert _ids(mapped.json()) == {one}

    # Municipality-wide staff see all three, and the queue names each one's ward by place.
    full = (await world.client.get("/api/v1/staff/queue", headers=everyone)).json()
    assert _ids(full) == {one, two, nowhere}
    wards = {item["id"]: (item["ward"] or {}).get("code") for item in full["items"]}
    assert wards == {one: "1", two: "2", nowhere: None}


async def test_ward_staff_cant_open_or_act_on_another_ward(world: World) -> None:  # noqa: F811
    one, two, _ = await _setup(world)
    ward_1 = await _ward_staff(world, "1")
    assert (
        await world.client.get(f"/api/v1/incidents/{one}/inspector", headers=ward_1)
    ).status_code == 200
    other = await world.client.get(f"/api/v1/incidents/{two}/inspector", headers=ward_1)
    assert other.status_code == 403
    assert "wards" in other.json()["detail"]
    assert (await world.client.get(f"/api/v1/incidents/{two}", headers=ward_1)).status_code == 404
    reject = await world.client.post(
        f"/api/v1/incidents/{two}/reject",
        json={"reason_code": "DUPLICATE", "reason": "Same as the one on the main road"},
        headers=ward_1,
    )
    assert reject.status_code == 403


async def test_ward_staff_filters_and_analytics(world: World) -> None:  # noqa: F811
    await _setup(world)
    ward_1 = await _ward_staff(world, "1")
    assert (await world.client.get("/api/v1/staff/queue?ward=2", headers=ward_1)).status_code == 403
    assert (
        await world.client.get("/api/v1/staff/analytics?ward=2", headers=ward_1)
    ).status_code == 403
    mine = await world.client.get("/api/v1/staff/analytics", headers=ward_1)
    assert mine.status_code == 200, mine.text
    by_ward = {row["ward_code"]: row for row in mine.json()["by_ward"]}
    assert set(by_ward) == {"1"} and by_ward["1"]["reported"] == 1


async def test_ward_staff_alert_only_their_wards(world: World) -> None:  # noqa: F811
    await _setup(world)
    ward_1 = await _ward_staff(world, "1")
    url = "/api/v1/official/area-alerts"
    other_ward = await world.client.post(
        url, json=_body(area={"kind": "WARD", "ward": "2"}), headers=ward_1
    )
    assert other_ward.status_code == 403
    far_circle = _body(area={"kind": "RADIUS", "lat": 27.73, "lon": 85.31, "radius_m": 200})
    assert (await world.client.post(url, json=far_circle, headers=ward_1)).status_code == 403
    own = _body(area={"kind": "RADIUS", "lat": 27.71, "lon": 85.31, "radius_m": 200})
    created = await world.client.post(url, json=own, headers=ward_1)
    assert created.status_code == 201, created.text


async def test_admin_sets_and_clears_an_accounts_wards(world: World) -> None:  # noqa: F811
    await _setup(world)
    admin = await world.token(UserRole.SYSTEM_ADMIN, municipality=None)
    code = await _code(world, "A")
    made = await world.client.post(
        "/api/v1/admin/staff",
        json={
            "username": f"w{uuid.uuid4().hex[:8]}",
            "role": "MUNICIPAL_OPERATOR",
            "municipality_code": code,
            "ward_codes": ["2", "1"],
        },
        headers=admin,
    )
    assert made.status_code == 201, made.text
    assert [w["code"] for w in made.json()["wards"]] == ["1", "2"]
    user_id = made.json()["id"]
    bad = await world.client.patch(
        f"/api/v1/admin/staff/{user_id}", json={"ward_codes": ["99"]}, headers=admin
    )
    assert bad.status_code == 422 and bad.json()["detail"]["wards"] == ["99"]
    cleared = await world.client.patch(
        f"/api/v1/admin/staff/{user_id}", json={"ward_codes": []}, headers=admin
    )
    assert cleared.status_code == 200 and cleared.json()["wards"] == []
