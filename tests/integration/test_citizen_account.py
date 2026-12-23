# ruff: noqa: F811  (the `world` fixture is imported from the road-update tests)
"""A citizen's own account: settings, saved places, a copy of their data, erasure."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select

from app.account import erase as erase_module
from app.alerts import engine
from app.domain.core_models import MediaAsset, ObservationMedia, User
from app.domain.enums import (
    IncidentCategory,
    IncidentStatus,
    ObservationDataType,
    ObservationSourceType,
    PublicVisibilityState,
    UserRole,
)
from app.domain.models import Incident, Observation
from app.roadevidence.models import RoadEvidenceItem
from tests.integration.test_alerts import BC, HOME, _alerts, _assessment, _subscribe, _user_id
from tests.integration.test_phase_d_gate import _citizen
from tests.integration.test_road_updates_api import PASSWORD, World, world  # noqa: F401

pytestmark = pytest.mark.asyncio


async def test_settings_and_places(world: World) -> None:
    me = await _citizen(world, age_days=30)
    settings = (await world.client.get("/api/v1/me/notification-settings", headers=me)).json()
    assert settings["push_enabled"] is True and settings["quiet_hours"] is None

    body = {
        "language": "ne",
        "push_enabled": True,
        "alerts": {"road_reports": False, "official": True, "rain": True, "report_updates": True},
        "quiet_hours": {"start": "22:00", "end": "07:00", "allow_official": True},
        "timezone": "Asia/Kathmandu",
    }
    saved = await world.client.put("/api/v1/me/notification-settings", json=body, headers=me)
    assert saved.status_code == 200, saved.text
    assert saved.json()["quiet_hours"]["start"] == "22:00"
    bad = {**body, "quiet_hours": {"start": "25:00", "end": "07:00"}}
    assert (
        await world.client.put("/api/v1/me/notification-settings", json=bad, headers=me)
    ).status_code == 422
    profile = (await world.client.get("/api/v1/me", headers=me)).json()
    assert profile["notification_settings"]["language"] == "ne"

    home = await world.client.post(
        "/api/v1/me/places",
        json={"name": "Home", "kind": "HOME", "lat": 27.7, "lon": 85.3},
        headers=me,
    )
    assert home.status_code == 201, home.text
    place_id = home.json()["id"]
    moved = await world.client.patch(
        f"/api/v1/me/places/{place_id}", json={"name": "Flat"}, headers=me
    )
    assert moved.json()["name"] == "Flat"
    other = await _citizen(world, age_days=30)
    assert (
        await world.client.delete(f"/api/v1/me/places/{place_id}", headers=other)
    ).status_code == 404  # someone else's place
    listed = (await world.client.get("/api/v1/me/places", headers=me)).json()
    assert [p["name"] for p in listed] == ["Flat"]
    assert (
        await world.client.delete(f"/api/v1/me/places/{place_id}", headers=me)
    ).status_code == 204


async def test_turned_off_alerts_are_not_filed_and_quiet_hours_keep_the_phone_quiet(
    world: World,
) -> None:
    follower = await _citizen(world, age_days=30)
    await _subscribe(world, follower, HOME)
    now = datetime.now(UTC)
    base = {
        "language": "en",
        "push_enabled": True,
        "alerts": {"road_reports": False, "official": True, "rain": True, "report_updates": True},
        "quiet_hours": None,
        "timezone": "UTC",
    }
    await world.client.put("/api/v1/me/notification-settings", json=base, headers=follower)
    await _assessment(world, BC, "LIKELY_BLOCKED", now - timedelta(minutes=2))
    outcome = await engine.run(world.factory, now=now)
    assert (outcome.created, outcome.muted) == (0, 1)

    # Quiet all day (00:00 to 23:59 UTC): filed and listed, but not pushed.
    quiet = {
        **base,
        "alerts": {**base["alerts"], "road_reports": True},
        "quiet_hours": {"start": "00:00", "end": "23:59", "allow_official": True},
    }
    await world.client.put("/api/v1/me/notification-settings", json=quiet, headers=follower)
    await _assessment(world, BC, "OPEN", now + timedelta(minutes=1))
    await _assessment(world, BC, "LIKELY_BLOCKED", now + timedelta(minutes=2))
    later = await engine.run(world.factory, now=now + timedelta(minutes=3))
    assert later.created == 1
    [alert] = (await _alerts(world, follower))["alerts"]
    assert alert["push_status"] == "QUIET_HOURS"


async def _report(
    world: World, user_id: uuid.UUID, *, incident: Incident | None, photo: bool
) -> tuple[uuid.UUID, uuid.UUID | None]:
    async with world.factory() as db:
        observation = Observation(
            id=uuid.uuid4(),
            municipality_id=await world.municipality("A"),
            submitting_user_id=user_id,
            source_type=ObservationSourceType.CITIZEN,
            source_provider_id=f"client-{uuid.uuid4().hex[:6]}",
            data_type=ObservationDataType.IMAGE if photo else ObservationDataType.TEXT,
            submitter_category=IncidentCategory.POTHOLE,
            description="Outside my house at number 12",
            raw_payload={"phone": "my model"},
            incident_id=incident.id if incident else None,
        )
        db.add(observation)
        await db.flush()
        asset_id = None
        if photo:
            asset = MediaAsset(
                id=uuid.uuid4(),
                storage_key=f"test/{uuid.uuid4().hex}.jpg",
                mime_type="image/jpeg",
                size_bytes=10,
                integrity_sha256="0" * 64,
            )
            db.add(asset)
            await db.flush()
            db.add(ObservationMedia(observation_id=observation.id, media_asset_id=asset.id))
            asset_id = asset.id
        await db.commit()
        return observation.id, asset_id


async def test_erasing_keeps_counts_and_evidence_and_removes_the_person(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    me = await _citizen(world, age_days=30)
    user_id = await _user_id(world, me)
    removed: list[str] = []
    monkeypatch.setattr(erase_module, "s3_delete", lambda: removed.append)
    async with world.factory() as db:
        incident = Incident(
            id=uuid.uuid4(),
            municipality_id=await world.municipality("A"),
            canonical_category=IncidentCategory.POTHOLE,
            status=IncidentStatus.VERIFIED,
            public_visibility_status=PublicVisibilityState.VERIFIED_PUBLIC,
            observation_count=1,
        )
        db.add(incident)
        await db.commit()
    evidence_report, evidence_photo = await _report(world, user_id, incident=incident, photo=True)
    loose_report, loose_photo = await _report(world, user_id, incident=None, photo=True)
    async with world.factory() as db:
        db.add(
            RoadEvidenceItem(
                id=uuid.uuid4(),
                road_stretch_id=BC,
                kind="CITIZEN_REPORT",
                condition="IMPASSABLE",
                reporter_user_id=user_id,
                observed_at=datetime.now(UTC),
                notes="near my gate",
                source_hash="a" * 64,
                device_hash="b" * 64,
                reporter_since=datetime.now(UTC) - timedelta(days=30),
            )
        )
        await db.commit()
    await world.client.post(
        "/api/v1/me/places", json={"name": "Home", "lat": 27.7, "lon": 85.3}, headers=me
    )

    copy = (await world.client.get("/api/v1/me/export", headers=me)).json()
    assert {r["description"] for r in copy["reports"]} == {"Outside my house at number 12"}
    assert copy["saved_places"][0]["name"] == "Home"

    async def erase(body: dict[str, Any]) -> Any:
        return await world.client.request("DELETE", "/api/v1/me", json=body, headers=me)

    assert (await erase({"password": "wrong", "confirm": "DELETE MY ACCOUNT"})).status_code == 403
    assert (await erase({"password": PASSWORD, "confirm": "yes"})).status_code == 422
    done = await erase({"password": PASSWORD, "confirm": "DELETE MY ACCOUNT"})
    assert done.status_code == 200, done.text
    result = done.json()
    assert result["reports_anonymised"] == 2 and result["photos_deleted"] == 1
    assert result["photos_kept_as_evidence"] == 1 and result["road_reports_anonymised"] == 1

    async with world.factory() as db:
        user = await db.get(User, user_id)
        assert user is not None and not user.is_active and user.display_name is None
        for report_id in (evidence_report, loose_report):
            row = await db.get(Observation, report_id)
            assert row is not None and row.submitting_user_id is None
            assert row.description is None and row.raw_payload is None
        assert await db.get(MediaAsset, evidence_photo) is not None  # still evidence
        assert await db.get(MediaAsset, loose_photo) is None
        item = (
            (
                await db.execute(
                    select(RoadEvidenceItem).where(RoadEvidenceItem.road_stretch_id == BC)
                )
            )
            .scalars()
            .first()
        )
        assert item is not None and item.reporter_user_id is None and item.notes is None
        assert item.condition == "IMPASSABLE"  # the report itself stays
        kept = await db.get(Incident, incident.id)
        assert kept is not None and kept.observation_count == 1
    assert len(removed) == 1  # the loose photo's stored file
    assert (await world.client.get("/api/v1/me", headers=me)).status_code == 401  # signed out


async def test_staff_cannot_erase_themselves(world: World) -> None:
    officer = await world.token(UserRole.MUNICIPAL_OPERATOR)
    response = await world.client.request(
        "DELETE",
        "/api/v1/me",
        json={"password": PASSWORD, "confirm": "DELETE MY ACCOUNT"},
        headers=officer,
    )
    assert response.status_code == 403
