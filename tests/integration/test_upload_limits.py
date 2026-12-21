# ruff: noqa: F811  (the `world` fixture is imported from the road-update tests)
"""Security checklist: upload size and type limits on POST /media/uploads."""

from __future__ import annotations

import pytest

from app.domain.enums import UserRole
from app.infrastructure.config import settings
from tests.integration.test_road_updates_api import World, world  # noqa: F401

pytestmark = pytest.mark.asyncio
URL = "/api/v1/media/uploads"
SHA = "a" * 64


async def test_uploads_need_a_sign_in_and_respect_size_and_type(world: World) -> None:
    body = {"mime_type": "image/jpeg", "size_bytes": 1000, "integrity_sha256": SHA}
    assert (await world.client.post(URL, json=body)).status_code == 401
    citizen = await world.token(UserRole.CITIZEN)
    too_big = body | {"size_bytes": settings.max_upload_bytes + 1}
    assert (await world.client.post(URL, json=too_big, headers=citizen)).status_code == 413
    for kind in ("text/html", "image/svg+xml", "application/x-msdownload"):
        wrong = body | {"mime_type": kind}
        assert (await world.client.post(URL, json=wrong, headers=citizen)).status_code == 415
    empty = body | {"size_bytes": 0}
    assert (await world.client.post(URL, json=empty, headers=citizen)).status_code == 422
