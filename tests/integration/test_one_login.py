# ruff: noqa: F811  (the `world` fixture is imported from the road-update tests)
"""One login for officials, citizens and the mobile app; no identity-proxy shortcut."""

from __future__ import annotations

import httpx
import pytest

from app.domain.enums import UserRole
from app.infrastructure.config import settings
from tests.integration.test_road_updates_api import PASSWORD, World, world  # noqa: F401

pytestmark = pytest.mark.asyncio

SIGNUP = {"username": "Asha_K", "password": "a long enough password", "municipality_code": ""}


async def _signup(world: World, **override: object) -> httpx.Response:
    code = await world.municipality("A")
    async with world.factory() as db:
        from app.domain.core_models import Municipality

        municipality = await db.get(Municipality, code)
        assert municipality is not None
        municipality_code = municipality.code
    body = {**SIGNUP, "municipality_code": municipality_code, **override}
    return await world.client.post("/api/v1/auth/register", json=body)


async def test_citizen_signs_up_and_uses_the_same_token_everywhere(world: World) -> None:
    response = await _signup(world, username=f"asha{id(world)}")
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["official"]["role"] == "CITIZEN"
    auth = {"Authorization": f"Bearer {body['token']}"}

    me = await world.client.get("/api/v1/auth/me", headers=auth)
    assert (me.status_code, me.json()["role"]) == (200, "CITIZEN")
    # The same token reaches a route that used to need the proxy headers.
    created = await world.client.post(
        "/api/v1/observations",
        json={"latitude": 27.7, "longitude": 85.3, "observed_at": "2026-01-01T00:00:00Z"},
        headers=auth,
    )
    assert created.status_code == 202, created.text
    # And the same login works again later, at either path.
    again = await world.client.post(
        "/api/v1/auth/login",
        json={"username": body["official"]["username"], "password": SIGNUP["password"]},
    )
    assert again.status_code == 200
    out = await world.client.post("/api/v1/auth/logout", headers=auth)
    assert out.status_code == 204
    assert (await world.client.get("/api/v1/auth/me", headers=auth)).status_code == 401


async def test_sign_up_can_only_make_a_citizen(world: World) -> None:
    for extra in ({"role": "SYSTEM_ADMIN"}, {"municipality_id": "x"}):
        response = await _signup(world, username=f"x{id(extra)}", **extra)
        assert response.status_code == 422  # unknown fields are refused, not ignored
    taken = f"dup{id(world)}"
    assert (await _signup(world, username=taken)).status_code == 201
    assert (await _signup(world, username=taken.upper())).status_code == 409
    assert (await _signup(world, username="short_pw", password="short")).status_code == 422
    assert (await _signup(world, username="nowhere", municipality_code="nope")).status_code == 422


async def test_a_citizen_cannot_use_staff_routes(world: World) -> None:
    citizen = await world.token(UserRole.CITIZEN)
    for path in ("/api/v1/official/road-updates", "/api/v1/incidents"):
        assert (await world.client.get(path, headers=citizen)).status_code == 403
    staff = await world.token(UserRole.MUNICIPAL_OPERATOR)
    assert (
        await world.client.get("/api/v1/official/road-updates", headers=staff)
    ).status_code == 200


async def test_identity_proxy_headers_no_longer_authenticate(world: World) -> None:
    assert not hasattr(settings, "identity_proxy_shared_secret")
    headers = {
        "X-Civix-User-Id": "00000000-0000-0000-0000-000000000001",
        "X-Civix-Role": "SYSTEM_ADMIN",
        "X-Civix-Identity-Secret": "anything",
    }
    for path in ("/api/v1/incidents", "/api/v1/official/road-updates"):
        assert (await world.client.get(path, headers=headers)).status_code == 401
    # A made-up token is no better than a made-up header.
    forged = {"Authorization": "Bearer " + "a" * 43}
    assert (await world.client.get("/api/v1/incidents", headers=forged)).status_code == 401
    assert PASSWORD  # the staff password helper is shared with the road-update tests
