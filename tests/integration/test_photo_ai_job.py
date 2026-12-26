# ruff: noqa: F811  (the `world` fixture is imported from the road-update tests)
"""The photo AI job with a fake detector: results are stored, passed to road evidence,
and one photo, or twenty, never closes a road."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, text

from app.domain.core_models import MediaAsset
from app.domain.enums import UserRole
from app.infrastructure.config import settings
from app.photoai.detector import Detection, load_detector
from app.photoai.jobs import PhotoMissing, assess_pending
from app.photoai.models import PhotoAssessment
from app.routing.osm_network import stretch_id
from tests.integration.test_road_updates_api import World, world  # noqa: F401
from tests.unit.test_road_network import LAT
from tests.unit.test_routing_api import TRIP, _stretches

pytestmark = pytest.mark.asyncio

BC = stretch_id([2, 3])
NEAR_BC = {"latitude": LAT + 0.0001, "longitude": 85.303}


class FakeDetector:
    model_version = "fake-damage-1"

    def __init__(self, label: str = "pothole", confidence: float = 0.9) -> None:
        self.label, self.confidence = label, confidence
        self.seen = 0

    def detect(self, image: bytes) -> list[Detection]:
        self.seen += 1
        return [Detection(self.label, self.confidence, (0.4, 0.4, 0.6, 0.6))]


@pytest.fixture(autouse=True)
def _setup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "trusted_proxy_hops", 1)
    load_detector.cache_clear()


async def _photo(world: World) -> str:
    asset = MediaAsset(
        id=uuid.uuid4(),
        storage_key=f"original/test/{uuid.uuid4().hex}.jpg",
        mime_type="image/jpeg",
        size_bytes=10,
        integrity_sha256="0" * 64,
    )
    async with world.factory() as db:
        db.add(asset)
        await db.commit()
    return str(asset.id)


async def _report(world: World, headers: dict[str, str], photos: list[str], n: int) -> str:
    response = await world.client.post(
        "/api/v1/observations",
        json={
            **NEAR_BC,
            "observed_at": datetime.now(UTC).isoformat(),
            "category_suggested": "OTHER",  # says nothing about the road by itself
            "media_asset_ids": photos,
        },
        headers=headers | {"X-Forwarded-For": f"198.51.100.{n}"},
    )
    assert response.status_code == 202, response.text
    return response.json()["observation_id"]  # type: ignore[no-any-return]


async def _citizen(world: World) -> dict[str, str]:
    username = await world.official(UserRole.CITIZEN)
    async with world.factory() as db:
        await db.execute(
            text("UPDATE users SET created_at = :at WHERE external_subject = :subject"),
            {"at": datetime.now(UTC) - timedelta(days=60), "subject": f"test:{username}"},
        )
        await db.commit()
    response = await world.login(username)
    return {"Authorization": f"Bearer {response.json()['token']}"}


async def _fetch(key: str) -> bytes:
    return b"jpeg bytes"


async def test_a_photo_is_assessed_stored_and_passed_to_road_evidence(world: World) -> None:
    citizen = await _citizen(world)
    photo = await _photo(world)
    observation = await _report(world, citizen, [photo], 1)
    detector = FakeDetector()
    board = world.service.evidence_board
    outcome = await assess_pending(world.factory, detector, _fetch, board)
    assert (outcome.assessed, outcome.to_road) == (1, 1)

    async with world.factory() as db:
        [row] = (await db.execute(select(PhotoAssessment))).scalars().all()
    assert (str(row.media_asset_id), str(row.observation_id)) == (photo, observation)
    assert (row.status, row.model_version, row.road_condition) == (
        "ASSESSED",
        "fake-damage-1",
        "DIFFICULT",
    )
    assert row.detections == [
        {
            "class": "pothole",
            "category": "road_damage",  # its report category (photo AI contract 2.0)
            "confidence": 0.9,
            "box": [0.4, 0.4, 0.6, 0.6],
            "media_asset_id": photo,  # the photo the box is on
        }
    ]

    # It is photo evidence for that road, and the rules judge it as any photo.
    result = await board.assess(BC)
    assert "PHOTO_PARTIAL" in {r.code for r in result.reasons}
    assert result.status.value in {"OPEN", "CAUTION"}

    # Already assessed photos are not looked at again.
    again = await assess_pending(world.factory, detector, _fetch, board)
    assert (again.assessed, detector.seen) == (0, 1)

    mine = (await world.client.get("/api/v1/observations/mine", headers=citizen)).json()
    view = mine[0]["photo_ai"]
    assert (view["status"], view["model_version"], view["road_condition"]) == (
        "assessed",
        "fake-damage-1",
        "DIFFICULT",
    )
    assert view["detections"][0]["class"] == "pothole"


async def test_a_crack_photo_is_stored_as_road_damage_but_gives_no_road_evidence(
    world: World,
) -> None:
    citizen = await _citizen(world)
    photo = await _photo(world)
    await _report(world, citizen, [photo], 7)
    board = world.service.evidence_board
    outcome = await assess_pending(world.factory, FakeDetector("crack", 0.95), _fetch, board)
    assert (outcome.assessed, outcome.to_road) == (1, 0)
    async with world.factory() as db:
        [row] = (await db.execute(select(PhotoAssessment))).scalars().all()
    assert row.status == "ASSESSED" and row.road_condition is None
    assert row.detections[0]["class"] == "crack"
    assert row.detections[0]["category"] == "road_damage"
    result = await board.assess(BC)
    assert not {r.code for r in result.reasons} & {"PHOTO_PARTIAL", "PHOTO_CONFIRMED"}
    assert result.status.value == "UNKNOWN"  # the road has no evidence at all


async def test_twenty_photos_of_a_fallen_tree_never_close_the_road(world: World) -> None:
    citizen = await _citizen(world)
    for n in range(4):
        await _report(world, citizen, [await _photo(world) for _ in range(5)], n + 1)
    before = await world.client.post("/api/v1/routes/plan", json=TRIP)
    board = world.service.evidence_board
    outcome = await assess_pending(
        world.factory, FakeDetector("fallen tree", 1.0), _fetch, board, batch=50
    )
    assert outcome.assessed == 20 and outcome.to_road == 20
    result = await board.assess(BC)
    assert result.status.value != "LIKELY_BLOCKED"  # photos alone are capped
    await board.refresh()
    assert all(not effect.blocked for effect in board.effects())
    after = await world.client.post("/api/v1/routes/plan", json=TRIP)
    assert BC in _stretches(before.json()) and after.status_code == 200


async def test_missing_photos_wait_a_while_then_fail(world: World) -> None:
    citizen = await _citizen(world)
    photo = await _photo(world)
    await _report(world, citizen, [photo], 1)

    async def missing(key: str) -> bytes:
        raise PhotoMissing(key)

    board = world.service.evidence_board
    waited = await assess_pending(world.factory, FakeDetector(), missing, board)
    assert (waited.waiting, waited.failed) == (1, 0)
    later = datetime.now(UTC) + timedelta(hours=2)
    failed = await assess_pending(world.factory, FakeDetector(), missing, board, now=later)
    assert failed.failed == 1
    async with world.factory() as db:
        [row] = (await db.execute(select(PhotoAssessment))).scalars().all()
    assert (row.status, row.error) == ("FAILED", "Photo not uploaded")


async def test_reports_say_not_assessed_when_photo_ai_is_off(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "civix_damage_model", None)
    citizen = await _citizen(world)
    response = await world.client.post(
        "/api/v1/observations",
        json={
            **NEAR_BC,
            "observed_at": datetime.now(UTC).isoformat(),
            "media_asset_ids": [await _photo(world)],
        },
        headers=citizen | {"X-Forwarded-For": "198.51.100.40"},
    )
    body: dict[str, Any] = response.json()
    assert body["photo_ai"] == {
        "status": "not_assessed",
        "reason": "CIVIX_DAMAGE_MODEL is not set",
        "photos": 1,
    }
    mine = (await world.client.get("/api/v1/observations/mine", headers=citizen)).json()
    assert mine[0]["photo_ai"]["status"] == "not_assessed"
