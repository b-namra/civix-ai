# ruff: noqa: F811  (the `world` fixture is imported from the road-update tests)
"""POST /media/uploads then /complete: wrong or oversize files are rejected and deleted,
and a report can't use them."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime

import pytest

from app.api.routes import media
from app.domain.enums import UserRole
from app.infrastructure.config import settings
from app.services.object_storage import ObjectStorageService
from tests.integration.test_road_updates_api import World, world  # noqa: F401
from tests.unit.test_road_network import LAT
from tests.unit.test_upload_checks import JPEG, FakeS3

pytestmark = pytest.mark.asyncio


@pytest.fixture
def s3(monkeypatch: pytest.MonkeyPatch) -> FakeS3:
    fake = FakeS3()
    monkeypatch.setattr(media, "ObjectStorageService", lambda: ObjectStorageService(lambda: fake))
    monkeypatch.setattr(settings, "trusted_proxy_hops", 1)
    return fake


async def _start(world: World, who: dict[str, str], size: int) -> dict[str, str]:
    body = {
        "mime_type": "image/jpeg",
        "size_bytes": size,
        "integrity_sha256": hashlib.sha256(JPEG).hexdigest(),
    }
    response = await world.client.post("/api/v1/media/uploads", json=body, headers=who)
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


async def _key(world: World, asset_id: str) -> str:
    from app.domain.core_models import MediaAsset

    async with world.factory() as db:
        asset = await db.get(MediaAsset, __import__("uuid").UUID(asset_id))
        assert asset is not None
        return asset.storage_key


async def test_a_good_photo_passes_and_a_bad_one_is_deleted(world: World, s3: FakeS3) -> None:
    citizen = await world.token(UserRole.CITIZEN)
    good = await _start(world, citizen, len(JPEG))
    assert good["required_content_length"] == str(len(JPEG))
    url = f"/api/v1/media/uploads/{good['media_asset_id']}/complete"
    early = await world.client.post(url, headers=citizen)
    assert early.status_code == 409  # nothing uploaded yet

    s3.put(await _key(world, good["media_asset_id"]), "image/jpeg", JPEG)
    done = await world.client.post(url, headers=citizen)
    assert done.status_code == 200 and done.json()["state"] == "UPLOADED"

    bad = await _start(world, citizen, 64)
    bad_key = await _key(world, bad["media_asset_id"])
    s3.put(bad_key, "image/jpeg", b"<html>" + b"x" * 58)  # says JPEG, isn't
    rejected = await world.client.post(
        f"/api/v1/media/uploads/{bad['media_asset_id']}/complete", headers=citizen
    )
    assert rejected.status_code == 422
    assert rejected.json()["detail"]["reason"] == "CONTENT_NOT_JPEG"
    assert bad_key in s3.deleted and bad_key not in s3.objects

    report = await world.client.post(
        "/api/v1/observations",
        json={
            "latitude": LAT,
            "longitude": 85.303,
            "observed_at": datetime.now(UTC).isoformat(),
            "media_asset_ids": [bad["media_asset_id"]],
        },
        headers=citizen | {"X-Forwarded-For": "198.51.100.77"},
    )
    assert report.status_code == 422
    assert report.json()["detail"]["code"] == "UPLOAD_REJECTED"


async def test_another_municipalitys_upload_is_not_found(world: World, s3: FakeS3) -> None:
    mine = await world.token(UserRole.CITIZEN, "A")
    theirs = await world.token(UserRole.CITIZEN, "B")
    upload = await _start(world, mine, len(JPEG))
    url = f"/api/v1/media/uploads/{upload['media_asset_id']}/complete"
    assert (await world.client.post(url, headers=theirs)).status_code == 404
    assert (await world.client.post(url)).status_code == 401


async def test_a_photo_finished_after_its_report_starts_the_photo_check(
    world: World, s3: FakeS3, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[int] = []
    monkeypatch.setattr(media, "request_photo_check", lambda: calls.append(1))
    citizen = await world.token(UserRole.CITIZEN)
    alone = await _start(world, citizen, len(JPEG))  # in no report
    s3.put(await _key(world, alone["media_asset_id"]), "image/jpeg", JPEG)
    url = f"/api/v1/media/uploads/{alone['media_asset_id']}/complete"
    assert (await world.client.post(url, headers=citizen)).status_code == 200
    assert calls == []  # no report yet: the report starts the check

    photo = await _start(world, citizen, len(JPEG))
    report = await world.client.post(
        "/api/v1/observations",
        json={
            "latitude": LAT,
            "longitude": 85.303,
            "observed_at": datetime.now(UTC).isoformat(),
            "media_asset_ids": [photo["media_asset_id"]],
        },
        headers=citizen | {"X-Forwarded-For": "198.51.100.78"},
    )
    assert report.status_code == 202, report.text
    s3.put(await _key(world, photo["media_asset_id"]), "image/jpeg", JPEG)
    done = await world.client.post(
        f"/api/v1/media/uploads/{photo['media_asset_id']}/complete", headers=citizen
    )
    assert done.status_code == 200 and calls == [1]
