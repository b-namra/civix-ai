# ruff: noqa: F811  (the `world` fixture is imported from the road-update tests)
"""The administrator's API: staff, offices, service targets, wards, rules, audit."""

from __future__ import annotations

import csv
import io
from typing import Any

import pytest

from app.domain.core_models import Municipality
from app.domain.enums import UserRole
from tests.integration.test_road_updates_api import World, world  # noqa: F401

pytestmark = pytest.mark.asyncio


async def _code(world: World) -> str:
    async with world.factory() as db:
        row = await db.get(Municipality, await world.municipality("A"))
        assert row is not None
        return row.code


async def _admin(world: World) -> dict[str, str]:
    return await world.token(UserRole.SYSTEM_ADMIN, municipality=None)


async def test_only_administrators_and_staff_accounts(world: World) -> None:
    supervisor = await world.token(UserRole.MUNICIPAL_SUPERVISOR)
    assert (await world.client.get("/api/v1/admin/staff", headers=supervisor)).status_code == 403
    admin = await _admin(world)
    code = await _code(world)

    made = await world.client.post(
        "/api/v1/admin/staff",
        json={
            "username": "ward5-operator",
            "role": "MUNICIPAL_OPERATOR",
            "municipality_code": code,
        },
        headers=admin,
    )
    assert made.status_code == 201, made.text
    person = made.json()
    first = person.pop("temporary_password")
    assert person["role"] == "MUNICIPAL_OPERATOR" and person["municipality"]["code"] == code
    again = await world.client.post(
        "/api/v1/admin/staff",
        json={
            "username": "ward5-operator",
            "role": "MUNICIPAL_OPERATOR",
            "municipality_code": code,
        },
        headers=admin,
    )
    assert again.status_code == 409
    citizen = await world.client.post(
        "/api/v1/admin/staff", json={"username": "someone", "role": "CITIZEN"}, headers=admin
    )
    assert citizen.status_code == 422

    signed_in = await world.login("ward5-operator", first)
    assert signed_in.status_code == 200, signed_in.text
    their = {"Authorization": f"Bearer {signed_in.json()['token']}"}
    assert (await world.client.get("/api/v1/me", headers=their)).status_code == 200

    url = f"/api/v1/admin/staff/{person['id']}"
    promoted = await world.client.patch(url, json={"role": "MUNICIPAL_REVIEWER"}, headers=admin)
    assert promoted.json()["role"] == "MUNICIPAL_REVIEWER"
    off = await world.client.patch(url, json={"active": False, "reason": "Left"}, headers=admin)
    assert off.json()["active"] is False
    assert (await world.client.get("/api/v1/me", headers=their)).status_code == 401
    await world.client.patch(url, json={"active": True}, headers=admin)
    reset = await world.client.post(f"{url}/reset-password", headers=admin)
    second = reset.json()["temporary_password"]
    assert second != first
    assert (await world.login("ward5-operator", first)).status_code == 401
    assert (await world.login("ward5-operator", second)).status_code == 200

    me = (await world.client.get("/api/v1/me", headers=admin)).json()
    selfish = await world.client.patch(
        f"/api/v1/admin/staff/{me['id']}", json={"active": False}, headers=admin
    )
    assert selfish.status_code == 409
    listed = (
        await world.client.get(
            "/api/v1/admin/staff", params={"municipality_code": code}, headers=admin
        )
    ).json()
    assert "ward5-operator" in [s["username"] for s in listed]
    assert all("password" not in key for s in listed for key in s)

    trail = await world.client.get(
        "/api/v1/admin/audit", params={"action": "admin.staff"}, headers=admin
    )
    actions = sorted({e["action"] for e in trail.json()["entries"]})
    assert actions == [
        "admin.staff.create",
        "admin.staff.edit",
        "admin.staff.reset_password",
    ]
    signins = await world.client.get(
        "/api/v1/admin/audit", params={"action": "auth.sign_in", "format": "csv"}, headers=admin
    )
    rows = list(csv.DictReader(io.StringIO(signins.text)))
    assert "ward5-operator" in {r["actor_username"] for r in rows}
    assert all(first not in line and second not in line for line in signins.text.splitlines())


async def test_offices_targets_and_boundaries(world: World) -> None:
    admin = await _admin(world)
    code = await _code(world)
    offices = {
        "offices": {"WARD_OFFICE": {"name_en": "Ward 5 Office", "name_ne": "वडा नं. ५ कार्यालय"}},
        "categories": {"ILLEGAL_DUMPING": "MUNICIPALITY"},
        "road_classes": {},
    }
    put = await world.client.put(
        f"/api/v1/admin/municipalities/{code}/offices", json=offices, headers=admin
    )
    assert put.status_code == 200, put.text
    view = put.json()
    assert view["categories"]["ILLEGAL_DUMPING"] == "MUNICIPALITY"
    assert {
        "key": "WARD_OFFICE",
        "name_en": "Ward 5 Office",
        "name_ne": "वडा नं. ५ कार्यालय",
    } in view["offices"]
    bad = {**offices, "categories": {"ILLEGAL_DUMPING": "NOPE"}}
    assert (
        await world.client.put(
            f"/api/v1/admin/municipalities/{code}/offices", json=bad, headers=admin
        )
    ).status_code == 422

    targets = await world.client.put(
        f"/api/v1/admin/municipalities/{code}/sla",
        json={"hours": {"garbage": {"high": 12}}},
        headers=admin,
    )
    assert targets.json()["hours"]["garbage"]["high"] == 12
    assert (
        await world.client.put(
            f"/api/v1/admin/municipalities/{code}/sla",
            json={"hours": {"garbage": {"urgent": 1}}},
            headers=admin,
        )
    ).status_code == 422

    square = [[85.30, 27.70], [85.31, 27.70], [85.31, 27.71], [85.30, 27.71], [85.30, 27.70]]
    geojson: dict[str, Any] = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"kind": "ward", "name": "Ward 5", "ward": "5", "municipality": code},
                "geometry": {"type": "Polygon", "coordinates": [square]},
            }
        ],
    }
    url = "/api/v1/admin/boundaries/import"
    dry = await world.client.post(
        url, json={"geojson": geojson, "source_version": "test-1", "dry_run": True}, headers=admin
    )
    assert dry.json() == {"dry_run": True, "read": {"municipalities": 0, "wards": 1}}
    done = await world.client.post(
        url, json={"geojson": geojson, "source_version": "test-1"}, headers=admin
    )
    assert done.status_code == 200, done.text
    assert done.json()["wards_added"] == 1
    wards = (
        await world.client.get(f"/api/v1/admin/municipalities/{code}/wards", headers=admin)
    ).json()
    assert [w["code"] for w in wards] == ["5"] and wards[0]["area_km2"] > 1
    broken = await world.client.post(
        url, json={"geojson": {"type": "nope"}, "source_version": "x"}, headers=admin
    )
    assert broken.status_code == 422


async def test_rules_change_within_bounds_and_apply(world: World) -> None:
    admin = await _admin(world)
    shown = (await world.client.get("/api/v1/admin/rules", headers=admin)).json()
    assert shown["version"] == 0 and shown["fixed"]["min_independent_blockers"] == 2
    assert shown["editable"]["block_threshold"]["value"] == 0.5

    changed = await world.client.put(
        "/api/v1/admin/rules",
        json={
            "values": {"block_threshold": 0.6, "citizen_half_life": 60},
            "reason": "Fewer false alarms",
        },
        headers=admin,
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["version"] == 1
    params = world.service.evidence_board.params
    assert params.block_threshold == 0.6 and params.citizen_half_life.total_seconds() == 3600

    for values in (
        {"caution_threshold": 0.65},  # above the block threshold
        {"min_independent_blockers": 1},  # fixed
        {"block_threshold": 2},  # out of bounds
    ):
        refused = await world.client.put(
            "/api/v1/admin/rules", json={"values": values, "reason": "Testing it"}, headers=admin
        )
        assert refused.status_code == 422, values
    history = (await world.client.get("/api/v1/admin/rules/history", headers=admin)).json()
    assert [h["version"] for h in history] == [1]
    assert history[0]["values"] == {"block_threshold": 0.6, "citizen_half_life": 60.0}
