"""Fixes from the release security review (23 December 2026)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import Point, box
from sqlalchemy import select, update

from app.api.main import app
from app.api.routes import staff_events
from app.domain.core_models import Municipality, User
from app.domain.enums import ObservationDataType, ObservationSourceType, UserRole
from app.domain.models import Observation, OfficialSession
from app.security.sessions import resolve_token
from tests.integration.test_phase_d_gate import _citizen
from tests.integration.test_road_updates_api import PASSWORD, World, world  # noqa: F401
from tests.integration.test_staff_ward_scope import IN_WARD_1, IN_WARD_2, _setup, _ward_staff

pytestmark = pytest.mark.asyncio


async def _observation_at(world: World, where: tuple[float, float]) -> str:  # noqa: F811
    async with world.factory() as db:
        row = Observation(
            id=uuid.uuid4(),
            municipality_id=await world.municipality("A"),
            source_type=ObservationSourceType.CITIZEN,
            data_type=ObservationDataType.TEXT,
            location=from_shape(Point(*where), srid=4326),
            observed_at=datetime.now(UTC),
            received_at=datetime.now(UTC),
            provenance={"kind": "CITIZEN_SUBMISSION"},
        )
        db.add(row)
        await db.commit()
        return str(row.id)


async def test_ward_staff_cant_merge_across_wards(world: World) -> None:  # noqa: F811
    one, two, _ = await _setup(world)
    ward_1 = await _ward_staff(world, "1")
    response = await world.client.post(
        f"/api/v1/duplicates/{one}/merge",
        json={"target_incident_id": two, "reason": "Looks the same"},
        headers=ward_1,
    )
    assert response.status_code == 403
    kept = await world.client.post(
        f"/api/v1/duplicates/{two}/keep-separate", json={"reason": "Different"}, headers=ward_1
    )
    assert kept.status_code == 403


async def test_ward_staff_see_only_their_wards_reports(world: World) -> None:  # noqa: F811
    await _setup(world)
    mine = await _observation_at(world, IN_WARD_1)
    other = await _observation_at(world, IN_WARD_2)
    ward_1 = await _ward_staff(world, "1")
    listed = {
        o["id"] for o in (await world.client.get("/api/v1/observations", headers=ward_1)).json()
    }
    assert mine in listed and other not in listed
    assert (
        await world.client.get(f"/api/v1/observations/{other}", headers=ward_1)
    ).status_code == 404


async def test_wrong_passwords_on_account_deletion_lock_it(world: World) -> None:  # noqa: F811
    citizen = await _citizen(world, age_days=30)
    body = {"password": "not-the-password", "confirm": "DELETE MY ACCOUNT"}
    codes = [
        (await world.client.request("DELETE", "/api/v1/me", json=body, headers=citizen)).status_code
        for _ in range(6)
    ]
    assert codes[:5] == [403] * 5 and codes[5] == 429
    right = {"password": PASSWORD, "confirm": "DELETE MY ACCOUNT"}
    locked = await world.client.request("DELETE", "/api/v1/me", json=right, headers=citizen)
    assert locked.status_code == 429  # even the right password waits out the lock


async def test_audit_csv_doesnt_carry_formulas(world: World) -> None:  # noqa: F811
    admin = await world.token(UserRole.SYSTEM_ADMIN, municipality=None)
    staff = await world.official(UserRole.MUNICIPAL_OPERATOR)
    async with world.factory() as db:
        user = (
            await db.execute(select(User).where(User.external_subject == f"test:{staff}"))
        ).scalar_one()
    edited = await world.client.patch(
        f"/api/v1/admin/staff/{user.id}",
        json={"display_name": "Ram", "reason": '=HYPERLINK("http://x","y")'},
        headers=admin,
    )
    assert edited.status_code == 200, edited.text
    csv = await world.client.get("/api/v1/admin/audit", params={"format": "csv"}, headers=admin)
    assert csv.status_code == 200
    assert "'=HYPERLINK" in csv.text and ",=HYPERLINK" not in csv.text


async def test_citizens_choose_only_a_served_municipality(world: World) -> None:  # noqa: F811
    citizen = await _citizen(world, age_days=30)
    async with world.factory() as db:
        db.add(
            Municipality(
                id=uuid.uuid4(),
                code="ZZ-SERVED",
                name="Served",
                boundary=from_shape(box(85.30, 27.70, 85.31, 27.71), srid=4326),
            )
        )
        db.add(Municipality(id=uuid.uuid4(), code="ZZ-UNLOADED", name="Unloaded"))
        await db.commit()
    out = await world.client.patch(
        "/api/v1/me", json={"municipality_code": "ZZ-UNLOADED"}, headers=citizen
    )
    assert out.status_code == 422
    served = await world.client.patch(
        "/api/v1/me", json={"municipality_code": "ZZ-SERVED"}, headers=citizen
    )
    assert served.status_code == 200, served.text


async def _staff_with_id(world: World) -> tuple[dict[str, str], uuid.UUID]:  # noqa: F811
    username = await world.official(UserRole.MUNICIPAL_SUPERVISOR)
    response = await world.login(username)
    assert response.status_code == 200, response.text
    async with world.factory() as db:
        user_id = (
            await db.execute(select(User.id).where(User.external_subject == f"test:{username}"))
        ).scalar_one()
    return {"Authorization": f"Bearer {response.json()['token']}"}, user_id


async def test_staff_streams_are_capped(
    world: World,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    staff, user_id = await _staff_with_id(world)
    monkeypatch.setitem(staff_events._open_streams, user_id, staff_events.MAX_STREAMS_PER_ACCOUNT)
    response = await world.client.get(
        "/api/v1/staff/events", params={"max_seconds": 1}, headers=staff
    )
    assert response.status_code == 429
    assert response.json()["detail"]["code"] == "TOO_MANY_STREAMS"


async def test_a_stream_ends_when_its_sign_in_ends(
    world: World,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(staff_events, "POLL_SECONDS", 0.05)
    monkeypatch.setattr(staff_events, "RECHECK_SECONDS", 0.0)
    staff, user_id = await _staff_with_id(world)
    async with world.factory() as db:
        identity = await resolve_token(db, staff["Authorization"][7:])
        assert identity is not None
        # The account signs out everywhere after the stream has started.
        await db.execute(
            update(OfficialSession)
            .where(OfficialSession.user_id == user_id)
            .values(revoked_at=datetime.now(UTC))
        )
        await db.commit()
    app.dependency_overrides[staff_events.get_stream_factory] = lambda: world.factory
    app.dependency_overrides[staff_events._staff] = lambda: identity.principal
    try:
        response = await world.client.get(
            "/api/v1/staff/events", params={"max_seconds": 2}, headers=staff
        )
    finally:
        app.dependency_overrides.pop(staff_events.get_stream_factory, None)
        app.dependency_overrides.pop(staff_events._staff, None)
    assert response.status_code == 200
    assert "event: ended" in response.text
