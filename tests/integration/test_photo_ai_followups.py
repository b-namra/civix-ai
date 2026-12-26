# ruff: noqa: F811  (the `world` fixture is imported from the road-update tests)
"""Photo AI follow-ups: each box says which photo it is on, the check starts when the
photos are ready and never analyses a photo twice."""

from __future__ import annotations

import os
import uuid
from typing import Any

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.domain.core_models import MediaAsset
from app.photoai import trigger
from app.photoai.detector import Detection
from app.photoai.jobs import PHOTO_LOCK_CLASS, assess_pending
from app.photoai.models import PhotoAssessment
from tests.integration.test_photo_ai_job import FakeDetector, _citizen, _fetch, _photo, _report
from tests.integration.test_road_updates_api import World, world  # noqa: F401


class PerPhoto:
    """One box per photo, labelled by the bytes it was given, counting every call."""

    model_version = "fake-2"

    def __init__(self) -> None:
        self.calls: list[bytes] = []

    def detect(self, image: bytes) -> list[Detection]:
        self.calls.append(image)
        label = "crack" if image.endswith(b"second") else "pothole"
        return [Detection(label, 0.8, (0.1, 0.2, 0.3, 0.4))]


@pytest.mark.asyncio
async def test_each_box_names_its_photo_in_the_report_order(world: World) -> None:
    citizen = await _citizen(world)
    first, second = await _photo(world), await _photo(world)
    await _report(world, citizen, [first, second], 1)
    async with world.factory() as db:
        keys = {
            str(a.id): a.storage_key
            for a in (await db.execute(select(MediaAsset))).scalars()
            if str(a.id) in {first, second}
        }

    async def fetch(key: str) -> bytes:
        return b"jpeg " + (b"second" if key == keys[second] else b"first")

    await assess_pending(world.factory, PerPhoto(), fetch, world.service.evidence_board)
    mine = (await world.client.get("/api/v1/observations/mine", headers=citizen)).json()
    view = mine[0]["photo_ai"]
    assert [p["media_asset_id"] for p in view["per_photo"]] == [first, second]
    assert [p["position"] for p in view["per_photo"]] == [0, 1]
    assert view["per_photo"][0]["detections"][0]["class"] == "pothole"
    assert view["per_photo"][1]["detections"][0]["class"] == "crack"
    assert {d["media_asset_id"] for d in view["detections"]} == {first, second}
    async with world.factory() as db:  # stored with the photo's id on each box
        rows = (await db.execute(select(PhotoAssessment))).scalars().all()
    assert all(d["media_asset_id"] == str(r.media_asset_id) for r in rows for d in r.detections)


@pytest.mark.asyncio
async def test_a_photo_another_run_is_on_is_skipped_then_done_once(world: World) -> None:
    citizen = await _citizen(world)
    photo = await _photo(world)
    await _report(world, citizen, [photo], 2)
    detector = FakeDetector()
    board = world.service.evidence_board
    # Another worker, on its own connection, is working on this photo.
    other = create_async_engine(os.environ["DATABASE_URL"], poolclass=NullPool)
    key = {"cls": PHOTO_LOCK_CLASS, "asset": photo}
    try:
        async with other.connect() as connection:
            assert await connection.scalar(
                text("SELECT pg_try_advisory_lock(:cls, hashtext(:asset))"), key
            )
            busy = await assess_pending(world.factory, detector, _fetch, board)
            assert busy.assessed == 0 and detector.seen == 0
            mine = (await world.client.get("/api/v1/observations/mine", headers=citizen)).json()
            assert "per_photo" not in mine[0]["photo_ai"]  # no result yet
            await connection.execute(text("SELECT pg_advisory_unlock(:cls, hashtext(:asset))"), key)
    finally:
        await other.dispose()
    done = await assess_pending(world.factory, detector, _fetch, board)
    assert done.assessed == 1 and detector.seen == 1
    again = await assess_pending(world.factory, detector, _fetch, board)
    assert again.assessed == 0 and detector.seen == 1  # never twice
    async with world.factory() as db:  # and this run let go of its lock
        free = await db.scalar(text("SELECT pg_try_advisory_lock(:cls, hashtext(:asset))"), key)
        await db.execute(text("SELECT pg_advisory_unlock(:cls, hashtext(:asset))"), key)
    assert free


@pytest.mark.asyncio
async def test_a_report_with_uploaded_photos_starts_the_check(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[int] = []
    monkeypatch.setattr(
        "app.api.routes.core_observations.request_photo_check", lambda: calls.append(1)
    )
    citizen = await _citizen(world)
    waiting = await _photo(world)
    await _report(world, citizen, [waiting], 4)
    assert calls == []  # its photo isn't uploaded yet
    ready = await _photo(world)
    async with world.factory() as db:
        await db.execute(
            update(MediaAsset)
            .where(MediaAsset.id == uuid.UUID(ready))
            .values(processing_state="UPLOADED")
        )
        await db.commit()
    await _report(world, citizen, [ready], 5)
    assert calls == [1]


def test_the_trigger_queues_the_job_and_never_fails_the_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent: list[tuple[str, dict[str, Any]]] = []

    class Client:
        def send_task(self, name: str, **options: Any) -> None:
            sent.append((name, options))

    monkeypatch.setattr(trigger, "_client", lambda: Client())
    trigger._send()
    assert sent == [("civix.assess_photos", {"retry": False, "ignore_result": True})]

    class Down:
        def send_task(self, *_: Any, **__: Any) -> None:
            raise ConnectionError("redis is down")

    monkeypatch.setattr(trigger, "_client", lambda: Down())
    trigger._send()  # logs, doesn't raise: the timer is the backup

    monkeypatch.setattr(trigger.settings, "civix_damage_model", None)
    started: list[int] = []
    monkeypatch.setattr(trigger.threading, "Thread", lambda **_: started.append(1))
    trigger.request_photo_check()
    assert started == []  # photo AI is off
