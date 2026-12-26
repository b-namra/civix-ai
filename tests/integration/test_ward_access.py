"""An account limited to wards stays limited: losing its wards leaves it no access to
act, never its whole municipality. Only an administrator widens it, and that is logged."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy import delete, select

from app.domain.core_models import AuditLog, Ward
from app.domain.enums import UserRole
from tests.integration.test_road_updates_api import World, world  # noqa: F401
from tests.integration.test_staff_ward_scope import _setup, _ward_staff
from tests.integration.test_valley_placement import _code

pytestmark = pytest.mark.asyncio


async def _make(world: World, admin: dict[str, str], **body: Any) -> dict[str, Any]:  # noqa: F811
    made = await world.client.post(
        "/api/v1/admin/staff",
        json={
            "username": f"w{uuid.uuid4().hex[:8]}",
            "role": "MUNICIPAL_OPERATOR",
            "municipality_code": await _code(world, "A"),
            **body,
        },
        headers=admin,
    )
    assert made.status_code == 201, made.text
    return dict(made.json())


async def test_a_ward_limited_account_whose_wards_are_deleted_gets_no_access(
    world: World,  # noqa: F811
) -> None:
    await _setup(world)
    staff = await _ward_staff(world, "1")
    assert (await world.client.get("/api/v1/incidents", headers=staff)).status_code == 200
    async with world.factory() as db:  # the ward goes away; its staff_wards rows cascade
        await db.execute(delete(Ward).where(Ward.code == "1"))
        await db.commit()
    for method, url in (
        ("GET", "/api/v1/incidents"),
        ("GET", "/api/v1/staff/analytics"),
        ("GET", "/api/v1/official/road-updates"),
    ):
        response = await world.client.request(method, url, headers=staff)
        assert response.status_code == 403, (url, response.text)
        assert response.json()["detail"]["code"] == "NO_WARDS"
    me = (await world.client.get("/api/v1/auth/official/me", headers=staff)).json()
    assert me["ward_access"] == "WARDS" and me["needs_wards"] is True
    assert me["ward_codes"] == []


async def test_admin_sees_it_needs_wards_and_clearing_wards_keeps_it_limited(
    world: World,  # noqa: F811
) -> None:
    await _setup(world)
    admin = await world.token(UserRole.SYSTEM_ADMIN, municipality=None)
    made = await _make(world, admin, ward_codes=["1"])
    assert made["ward_access"] == "WARDS" and made["needs_wards"] is False
    cleared = await world.client.patch(
        f"/api/v1/admin/staff/{made['id']}", json={"ward_codes": []}, headers=admin
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["ward_access"] == "WARDS" and cleared.json()["needs_wards"] is True
    listed = await world.client.get("/api/v1/admin/staff", headers=admin)
    row = next(s for s in listed.json() if s["id"] == made["id"])
    assert row["needs_wards"] is True


async def test_only_an_admin_makes_an_account_municipality_wide_and_it_is_logged(
    world: World,  # noqa: F811
) -> None:
    await _setup(world)
    admin = await world.token(UserRole.SYSTEM_ADMIN, municipality=None)
    made = await _make(world, admin, ward_codes=["1"])
    url = f"/api/v1/admin/staff/{made['id']}"
    supervisor = await world.token(UserRole.MUNICIPAL_SUPERVISOR)
    refused = await world.client.patch(
        url, json={"ward_access": "MUNICIPALITY"}, headers=supervisor
    )
    assert refused.status_code == 403
    mixed = await world.client.patch(
        url, json={"ward_access": "MUNICIPALITY", "ward_codes": ["1"]}, headers=admin
    )
    assert mixed.status_code == 422
    widened = await world.client.patch(
        url,
        json={"ward_access": "MUNICIPALITY", "reason": "Moved to the city desk"},
        headers=admin,
    )
    assert widened.status_code == 200, widened.text
    assert widened.json()["ward_access"] == "MUNICIPALITY" and widened.json()["wards"] == []
    async with world.factory() as db:
        logged = (
            await db.execute(
                select(AuditLog).where(
                    AuditLog.action == "admin.staff.make_municipality_wide",
                    AuditLog.resource_id == made["id"],
                )
            )
        ).scalar_one()
    assert logged.reason == "Moved to the city desk"
    assert logged.previous_value == {"ward_access": "WARDS"}


async def test_an_account_created_without_wards_is_municipality_wide(
    world: World,  # noqa: F811
) -> None:
    await _setup(world)
    admin = await world.token(UserRole.SYSTEM_ADMIN, municipality=None)
    made = await _make(world, admin)
    assert made["ward_access"] == "MUNICIPALITY" and made["needs_wards"] is False
    pending = await _make(world, admin, ward_access="WARDS")
    assert pending["ward_access"] == "WARDS" and pending["needs_wards"] is True
