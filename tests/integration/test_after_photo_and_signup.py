# ruff: noqa: F811  (the `city` and `world` fixtures come from shared test modules)
"""Signed after-photo links for the people who should see them; sign-up's default municipality."""

from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlparse

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.api.main import app
from app.domain.core_models import Municipality
from app.domain.enums import UserRole
from app.infrastructure.config import settings
from app.security.auth import get_principal
from app.security.rbac import Principal
from tests.integration.conftest import City, city  # noqa: F401
from tests.integration.response_helpers import Response
from tests.integration.test_road_updates_api import World, world  # noqa: F401

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def response(city: City) -> AsyncGenerator[Response, None]:
    helper = Response(city)
    try:
        yield helper
    finally:
        await helper.cleanup()


async def _get(city: City, path: str) -> tuple[int, dict]:  # type: ignore[type-arg]
    reply = await city.client.get(f"/api/v1{path}")
    return reply.status_code, reply.json()


async def test_the_reporter_and_staff_get_a_short_lived_link_to_the_after_photo(
    response: Response, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "s3_access_key", "test-key")
    monkeypatch.setattr(settings, "s3_secret_key", "test-secret")
    monkeypatch.setattr(settings, "after_photo_url_seconds", 120)
    city = response.city
    incident = await response.resolved()
    path = f"/incidents/{incident.id}/after-photo"

    city.act_as(UserRole.CITIZEN)  # the person whose report it is
    status, body = await _get(city, path)
    assert status == 200, body
    query = parse_qs(urlparse(body["url"]).query)
    assert query["X-Amz-Expires"] == ["120"] and "X-Amz-Signature" in query
    assert uuid.UUID(body["media_asset_id"]) == response.asset_ids[-1]
    expires = datetime.fromisoformat(body["expires_at"])
    assert 100 <= (expires - datetime.now(UTC)).total_seconds() <= 120

    city.act_as(UserRole.MUNICIPAL_VIEWER)
    assert (await _get(city, path))[0] == 200

    # Staff of another municipality, and other citizens, get the same "not found".
    city.act_as(UserRole.MUNICIPAL_VIEWER, municipality_id=uuid.uuid4())
    assert (await _get(city, path))[0] == 404
    stranger = Principal(user_id=uuid.uuid4(), role=UserRole.CITIZEN, municipality_id=None)
    app.dependency_overrides[get_principal] = lambda: stranger
    assert (await _get(city, path))[0] == 404


async def test_no_link_before_the_incident_is_resolved(response: Response) -> None:
    incident = await response.in_progress()
    response.city.act_as(UserRole.MUNICIPAL_VIEWER)
    status, _ = await _get(response.city, f"/incidents/{incident.id}/after-photo")
    assert status == 404
    assert (await _get(response.city, "/incidents/not-a-uuid/after-photo"))[0] == 404


async def test_sign_up_uses_the_default_municipality_when_none_is_given(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    mid = await world.municipality("Demo")
    async with world.factory() as db:
        code = (await db.execute(select(Municipality.code).where(Municipality.id == mid))).scalar()
    body = {"username": f"d{uuid.uuid4().hex[:8]}", "password": "a long enough password"}

    monkeypatch.setattr(settings, "default_municipality_code", None)
    refused = await world.client.post("/api/v1/auth/register", json=body)
    assert refused.status_code == 422

    monkeypatch.setattr(settings, "default_municipality_code", code)
    made = await world.client.post("/api/v1/auth/register", json=body)
    assert made.status_code == 201, made.text
    official = made.json()["official"]
    assert official["role"] == "CITIZEN" and official["municipality_id"] == str(mid)
    # A municipality the person names still wins over the default.
    other = await world.municipality("Other")
    async with world.factory() as db:
        other_code = (
            await db.execute(select(Municipality.code).where(Municipality.id == other))
        ).scalar()
    named = await world.client.post(
        "/api/v1/auth/register",
        json={**body, "username": f"n{uuid.uuid4().hex[:8]}", "municipality_code": other_code},
    )
    assert named.json()["official"]["municipality_id"] == str(other)
