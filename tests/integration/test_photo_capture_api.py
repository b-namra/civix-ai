# ruff: noqa: F811  (the `world` fixture is imported from the road-update tests)
"""What the app recorded about report photos: stored, checked and shown to the right people."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import MultiPolygon, Polygon
from sqlalchemy import select

from app.account import erase as erase_module
from app.api.routes.public import public_photos
from app.domain.core_models import IncidentObservation, MediaAsset, ObservationMedia, Ward
from app.domain.enums import FusionDecision, IncidentCategory, UserRole
from app.domain.models import Observation
from app.places import describe
from tests.integration.test_phase_d_gate import NEAR_BC, _citizen
from tests.integration.test_public_drilldown import _user_id
from tests.integration.test_road_updates_api import PASSWORD, World, world  # noqa: F401
from tests.integration.test_staff_work import _incident

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(60)]


async def _photo(world: World) -> str:
    async with world.factory() as db:
        asset = MediaAsset(
            id=uuid.uuid4(),
            storage_key=f"original/test/{uuid.uuid4().hex}.jpg",
            mime_type="image/jpeg",
            size_bytes=10,
            integrity_sha256="0" * 64,
            processing_state="READY",
        )
        db.add(asset)
        await db.commit()
        return str(asset.id)


async def _ward(world: World) -> uuid.UUID:
    """A ward around the report's pin."""
    lat, lon = NEAR_BC["latitude"], NEAR_BC["longitude"]
    square = Polygon(
        [
            (lon - 0.01, lat - 0.01),
            (lon + 0.01, lat - 0.01),
            (lon + 0.01, lat + 0.01),
            (lon - 0.01, lat + 0.01),
        ]
    )
    async with world.factory() as db:
        ward = Ward(
            municipality_id=await world.municipality("A"),
            code="7",
            name="Ward 7",
            name_ne="वडा ७",
            geometry=from_shape(MultiPolygon([square]), srid=4326),
        )
        db.add(ward)
        await db.commit()
        return ward.id


def _named_road(monkeypatch: pytest.MonkeyPatch, name: str = "Bagmati Road") -> None:
    async def fake(db: Any, points: list[tuple[float, float]]) -> list[Any]:
        return [SimpleNamespace(road=SimpleNamespace(name=name), near_road=None) for _ in points]

    monkeypatch.setattr(describe, "describe_points", fake)


async def _send(world: World, headers: dict[str, str], body: dict[str, Any], n: int = 1) -> Any:
    return await world.client.post(
        "/api/v1/observations",
        json={
            **NEAR_BC,
            "observed_at": datetime.now(UTC).isoformat(),
            "category_suggested": "OTHER",
            **body,
        },
        headers=headers | {"X-Forwarded-For": f"198.51.100.{n}"},
    )


async def _links(world: World, observation_id: str) -> list[ObservationMedia]:
    async with world.factory() as db:
        return list(
            (
                await db.execute(
                    select(ObservationMedia)
                    .where(ObservationMedia.observation_id == uuid.UUID(observation_id))
                    .order_by(ObservationMedia.position)
                )
            ).scalars()
        )


async def test_capture_is_stored_and_checked_and_never_refuses_a_report(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    _named_road(monkeypatch)
    ward_id = await _ward(world)
    me = await _citizen(world, age_days=30)
    in_app, picked, older = await _photo(world), await _photo(world), await _photo(world)
    now = datetime.now(UTC)
    lat, lon = NEAR_BC["latitude"], NEAR_BC["longitude"]
    sent = await _send(
        world,
        me,
        {
            "media_asset_ids": [in_app, picked, older],
            "media_capture": [
                {
                    "media_asset_id": in_app,
                    "source": "in_app",
                    "captured_at": (now - timedelta(minutes=2)).isoformat(),
                    "latitude": lat + 0.00002,
                    "longitude": lon,
                    "accuracy_m": 6,
                    "heading": 270,
                },
                {
                    # A clock a day off and a spot about 330 m away: kept, flagged.
                    "media_asset_id": picked,
                    "source": "upload",
                    "captured_at": (now - timedelta(days=1)).isoformat(),
                    "latitude": lat + 0.003,
                    "longitude": lon,
                    "accuracy_m": 20,
                },
            ],
        },
    )
    assert sent.status_code == 202, sent.text
    first, second, third = await _links(world, sent.json()["observation_id"])

    assert (first.capture_source, first.capture_time_check, first.capture_far_from_pin) == (
        "in_app",
        "ok",
        False,
    )
    assert first.capture_heading == 270 and first.capture_accuracy_m == 6
    assert first.capture_distance_m is not None and first.capture_distance_m < 5
    assert (first.capture_road_name, first.capture_ward_id) == ("Bagmati Road", ward_id)
    assert first.received_at is not None and abs(first.received_at - now) < timedelta(minutes=1)

    assert (second.capture_time_check, second.capture_far_from_pin) == ("mismatch", True)
    assert second.capture_distance_m == pytest.approx(333.6, abs=2)

    # A photo the app said nothing about: an upload with nothing recorded.
    assert (third.capture_source, third.captured_at, third.capture_latitude) == (
        "upload",
        None,
        None,
    )
    assert (third.capture_time_check, third.capture_far_from_pin) == ("unknown", False)
    assert third.received_at is not None


async def test_offline_reports_and_old_apps(world: World) -> None:
    me = await _citizen(world, age_days=30)
    photo = await _photo(world)
    taken = datetime.now(UTC) - timedelta(hours=3)
    later = await _send(
        world,
        me,
        {
            "media_asset_ids": [photo],
            "sent_later": True,
            "media_capture": [{"media_asset_id": photo, "captured_at": taken.isoformat()}],
        },
    )
    assert later.status_code == 202, later.text
    [link] = await _links(world, later.json()["observation_id"])
    assert (link.capture_source, link.capture_time_check) == ("upload", "sent_later")
    assert link.capture_road_name is None  # no position, so no road looked up

    old = await _send(world, me, {"media_asset_ids": [await _photo(world)]}, n=2)
    assert old.status_code == 202, old.text
    [plain] = await _links(world, old.json()["observation_id"])
    assert (plain.capture_source, plain.capture_time_check) == ("upload", "unknown")


async def test_impossible_values_get_422_and_save_nothing(world: World) -> None:
    me = await _citizen(world, age_days=30)
    photo = await _photo(world)
    for capture in (
        {"captured_at": "2026-12-26T11:40:00"},
        {"latitude": 27.7},
        {"latitude": 27.7, "longitude": 85.3, "accuracy_m": -1},
        {"heading": 400},
    ):
        refused = await _send(
            world,
            me,
            {"media_asset_ids": [photo], "media_capture": [{"media_asset_id": photo, **capture}]},
        )
        assert refused.status_code == 422, capture
    async with world.factory() as db:
        assert (
            await db.scalar(
                select(ObservationMedia).where(ObservationMedia.media_asset_id == uuid.UUID(photo))
            )
        ) is None


async def test_a_failed_road_lookup_still_keeps_the_report(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(db: Any, points: Any) -> Any:
        raise RuntimeError("map tables missing")

    monkeypatch.setattr(describe, "describe_points", broken)
    me = await _citizen(world, age_days=30)
    photo = await _photo(world)
    sent = await _send(
        world,
        me,
        {
            "media_asset_ids": [photo],
            "media_capture": [
                {"media_asset_id": photo, "latitude": NEAR_BC["latitude"], "longitude": 85.303}
            ],
        },
    )
    assert sent.status_code == 202, sent.text
    [link] = await _links(world, sent.json()["observation_id"])
    assert link.capture_latitude is not None and link.capture_road_name is None


async def test_who_sees_what(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    _named_road(monkeypatch)
    await _ward(world)
    me = await _citizen(world, age_days=30)
    photo = await _photo(world)
    taken = datetime(2026, 12, 25, 18, 30, tzinfo=UTC)  # 26 December in Kathmandu
    sent = await _send(
        world,
        me,
        {
            "media_asset_ids": [photo],
            "sent_later": True,
            "media_capture": [
                {
                    "media_asset_id": photo,
                    "source": "in_app",
                    "captured_at": taken.isoformat(),
                    "latitude": NEAR_BC["latitude"],
                    "longitude": NEAR_BC["longitude"],
                    "accuracy_m": 9,
                    "heading": 12.5,
                }
            ],
        },
    )
    assert sent.status_code == 202, sent.text
    observation_id = uuid.UUID(sent.json()["observation_id"])
    incident = await _incident(world, IncidentCategory.POTHOLE)
    async with world.factory() as db:
        report = await db.get(Observation, observation_id)
        assert report is not None
        report.incident_id = incident
        db.add(
            IncidentObservation(
                incident_id=incident,
                observation_id=observation_id,
                fusion_decision=FusionDecision.SAME_INCIDENT,
                score_version="test",
                explanation={},
            )
        )
        asset = await db.get(MediaAsset, uuid.UUID(photo))
        assert asset is not None
        asset.shown_publicly = True
        asset.shown_publicly_at = datetime.now(UTC)
        await db.commit()

    reviewer = await world.token(UserRole.MUNICIPAL_REVIEWER)
    inspector = await world.client.get(f"/api/v1/incidents/{incident}/inspector", headers=reviewer)
    assert inspector.status_code == 200, inspector.text
    [staff_photo] = [p for r in inspector.json()["reports"] for p in r["photos"]]
    capture = staff_photo["capture"]
    assert capture["basis"] == "RECORDED_BY_APP" and capture["source"] == "in_app"
    assert capture["position"] == {
        "latitude": NEAR_BC["latitude"],
        "longitude": NEAR_BC["longitude"],
        "accuracy_m": 9.0,
    }
    assert capture["heading"] == 12.5 and capture["road_name"] == "Bagmati Road"
    assert capture["ward"] == {"code": "7", "name": "Ward 7", "name_ne": "वडा ७"}
    assert capture["checks"]["time_check"] == "sent_later"
    assert capture["checks"]["time_ok"] is True and capture["checks"]["far_from_pin"] is False
    assert capture["captured_at"].startswith("2026-12-25T18:30:00")

    mine = (await world.client.get("/api/v1/observations/mine", headers=me)).json()
    [own] = [r for r in mine if r["observation_id"] == str(observation_id)]
    assert own["photos"][0]["capture"] == capture  # the person sees all of their own

    someone = await _citizen(world, age_days=30)
    theirs = (await world.client.get("/api/v1/observations/mine", headers=someone)).json()
    assert all(r["observation_id"] != str(observation_id) for r in theirs)

    async with world.factory() as db:
        [shown] = await public_photos(db, incident)
    assert shown["taken_on"].isoformat() == "2026-12-26"
    assert shown["road_name"] == "Bagmati Road"
    assert not {"capture", "latitude", "longitude", "position", "heading"} & set(shown)
    page = await world.client.get(f"/api/v1/public/incidents/{incident}")
    assert page.status_code == 200, page.text
    [public_photo] = page.json()["photos"]
    assert (public_photo["taken_on"], public_photo["road_name"]) == ("2026-12-26", "Bagmati Road")
    assert str(NEAR_BC["latitude"]) not in page.text


async def test_deleting_the_account_treats_capture_like_the_photo(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(erase_module, "s3_delete", lambda: lambda key: None)
    me = await _citizen(world, age_days=30)
    user_id = await _user_id(world, me)
    photo = await _photo(world)
    sent = await _send(
        world,
        me,
        {
            "media_asset_ids": [photo],
            "media_capture": [
                {
                    "media_asset_id": photo,
                    "source": "in_app",
                    "captured_at": datetime.now(UTC).isoformat(),
                    "latitude": NEAR_BC["latitude"],
                    "longitude": NEAR_BC["longitude"],
                }
            ],
        },
    )
    assert sent.status_code == 202, sent.text
    observation_id = uuid.UUID(sent.json()["observation_id"])

    copy = (await world.client.get("/api/v1/me/export", headers=me)).json()
    [report] = [r for r in copy["reports"] if r["id"] == str(observation_id)]
    assert report["photos"][0]["capture"]["position"]["latitude"] == NEAR_BC["latitude"]

    done = await world.client.request(
        "DELETE",
        "/api/v1/me",
        json={"password": PASSWORD, "confirm": "DELETE MY ACCOUNT"},
        headers=me,
    )
    assert done.status_code == 200, done.text
    async with world.factory() as db:
        assert await db.get(MediaAsset, uuid.UUID(photo)) is None
        left = await db.scalar(
            select(ObservationMedia).where(ObservationMedia.observation_id == observation_id)
        )
        assert left is None  # where and when it was taken went with the photo
        row = await db.get(Observation, observation_id)
        assert row is not None and row.submitting_user_id is None
    assert user_id
