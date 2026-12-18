"""One login for the whole API: officials, citizens and the mobile app.

Uses the rolled-back ``world`` fixture from the road update tests.
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from app.domain.enums import UserRole
from tests.integration.test_road_updates_api import World, world  # noqa: F401

INCIDENTS = "/api/v1/incidents"
ROAD_UPDATES = "/api/v1/official/road-updates"


def _bearer(response: object) -> dict[str, str]:
    return {"Authorization": f"Bearer {response.json()['token']}"}  # type: ignore[attr-defined]


@pytest.mark.asyncio
@pytest.mark.timeout(60)
async def test_citizen_signs_up_and_the_same_token_works_everywhere(world: World) -> None:  # noqa: F811
    response = await world.client.post(
        "/api/v1/auth/register",
        json={"username": "Asha.K", "password": "a long enough pass", "client": "MOBILE"},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["account"]["role"] == "CITIZEN"
    assert body["account"]["is_official"] is False
    assert body["account"]["client"] == "MOBILE"
    citizen = _bearer(response)

    me = await world.client.get("/api/v1/auth/me", headers=citizen)
    assert me.status_code == 200 and me.json()["username"] == "asha.k"
    # Signed in, but not allowed: 403, not 401.
    assert (await world.client.get(INCIDENTS, headers=citizen)).status_code == 403
    assert (await world.client.get(ROAD_UPDATES, headers=citizen)).status_code == 403

    # The same username can't be taken twice, and sign-up can't ask for a role.
    again = await world.client.post(
        "/api/v1/auth/register", json={"username": "asha.k", "password": "a long enough pass"}
    )
    assert again.status_code == 409
    sneaky = await world.client.post(
        "/api/v1/auth/register",
        json={"username": "boss", "password": "a long enough pass", "role": "SYSTEM_ADMIN"},
    )
    assert sneaky.status_code == 422

    # Same login from the website.
    web = await world.client.post(
        "/api/v1/auth/login", json={"username": "asha.k", "password": "a long enough pass"}
    )
    assert web.status_code == 200 and web.json()["account"]["client"] == "WEB"


@pytest.mark.asyncio
@pytest.mark.timeout(60)
async def test_official_signs_in_once_for_road_updates_and_incidents(world: World) -> None:  # noqa: F811
    username = await world.official(UserRole.MUNICIPAL_SUPERVISOR)
    response = await world.client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": "correct horse battery", "client": "MOBILE"},
    )
    assert response.status_code == 200, response.text
    official = _bearer(response)
    assert response.json()["account"]["is_official"] is True

    # One token for the official screen, the incident routes and the phone.
    assert (await world.client.get(ROAD_UPDATES, headers=official)).status_code == 200
    assert (await world.client.get(INCIDENTS, headers=official)).status_code == 200
    assert (await world.client.get("/api/v1/auth/official/me", headers=official)).status_code == 200

    # Officials' sessions stay short even on the phone; citizens stay signed in.
    citizen = await world.client.post(
        "/api/v1/auth/register",
        json={"username": "ram", "password": "a long enough pass", "client": "MOBILE"},
    )
    from datetime import datetime

    official_left = datetime.fromisoformat(response.json()["expires_at"])
    citizen_left = datetime.fromisoformat(citizen.json()["expires_at"])
    assert citizen_left - official_left > timedelta(days=1)

    assert (await world.client.post("/api/v1/auth/logout", headers=official)).status_code == 204
    assert (await world.client.get(INCIDENTS, headers=official)).status_code == 401


@pytest.mark.asyncio
@pytest.mark.timeout(60)
async def test_old_identity_proxy_headers_are_ignored(world: World) -> None:  # noqa: F811
    forged = {
        "X-Civix-User-Id": "00000000-0000-0000-0000-000000000001",
        "X-Civix-Role": "SYSTEM_ADMIN",
        "X-Civix-Identity-Secret": "anything",
    }
    assert (await world.client.get(INCIDENTS, headers=forged)).status_code == 401
    assert (await world.client.get(ROAD_UPDATES, headers=forged)).status_code == 401
    # A broken or stale token is never treated as anonymous.
    stale = {"Authorization": "Bearer no-such-session"}
    assert (await world.client.get("/api/v1/auth/me", headers=stale)).status_code == 401
