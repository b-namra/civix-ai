# ruff: noqa: F811  (the `world` fixture is imported from the road-update tests)
"""Public incident drill-down, and what it must never show."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import Point

from app.domain.core_models import IncidentObservation, MediaAsset, ObservationMedia
from app.domain.enums import (
    FusionDecision,
    IncidentCategory,
    IncidentStatus,
    ObservationDataType,
    ObservationSourceType,
    UserRole,
)
from app.domain.models import Incident, Observation
from tests.integration.test_phase_d_gate import _citizen
from tests.integration.test_report_assist import published  # noqa: F401
from tests.integration.test_road_updates_api import World, world  # noqa: F401
from tests.integration.test_staff_work import _incident
from tests.unit.test_road_network import LAT

pytestmark = pytest.mark.asyncio
LON = 85.303
SECRET_REPORT = "I live at house 12, call me on 9800000000"
PRIVATE_NOTE = "Internal: the contractor keeps missing deadlines"
PUBLIC_NOTE = "A crew is booked for Friday."


async def _photo_report(
    world: World, incident_id: uuid.UUID, user_id: uuid.UUID
) -> list[MediaAsset]:
    async with world.factory() as db:
        observation = Observation(
            id=uuid.uuid4(),
            municipality_id=await world.municipality("A"),
            submitting_user_id=user_id,
            source_type=ObservationSourceType.CITIZEN,
            data_type=ObservationDataType.IMAGE,
            submitter_category=IncidentCategory.POTHOLE,
            location=from_shape(Point(LON + 0.00007, LAT + 0.00003), srid=4326),
            observed_at=datetime.now(UTC),
            description=SECRET_REPORT,
            incident_id=incident_id,
        )
        db.add(observation)
        await db.flush()
        db.add(
            IncidentObservation(
                incident_id=incident_id,
                observation_id=observation.id,
                fusion_decision=FusionDecision.SAME_INCIDENT,
                score_version="test",
                explanation={},
            )
        )
        assets = []
        for position in range(2):
            asset = MediaAsset(
                id=uuid.uuid4(),
                storage_key=f"test/private-{uuid.uuid4().hex}.jpg",
                mime_type="image/jpeg",
                size_bytes=10,
                integrity_sha256="0" * 64,
                processing_state="READY",
            )
            db.add(asset)
            await db.flush()
            db.add(
                ObservationMedia(
                    observation_id=observation.id, media_asset_id=asset.id, position=position
                )
            )
            assets.append(asset)
        incident = await db.get(Incident, incident_id)
        assert incident is not None
        incident.observation_count += 1
        await db.commit()
        return assets


async def _user_id(world: World, headers: dict[str, str]) -> uuid.UUID:
    return uuid.UUID((await world.client.get("/api/v1/me", headers=headers)).json()["id"])


async def test_list_at_street_zoom_only(world: World) -> None:
    pothole = await _incident(world, IncidentCategory.POTHOLE, severity=0.8)
    await _incident(world, IncidentCategory.GARBAGE)
    await _incident(world, IncidentCategory.POTHOLE, public=False)
    await _incident(world, IncidentCategory.POTHOLE, status=IncidentStatus.DISMISSED)
    small = f"{LON - 0.003},{LAT - 0.003},{LON + 0.003},{LAT + 0.003}"
    found = (await world.client.get("/api/v1/public/incidents", params={"bbox": small})).json()
    assert found["too_large"] is False and found["count"] == 2
    roads = (
        await world.client.get(
            "/api/v1/public/incidents", params={"bbox": small, "category": "road_damage"}
        )
    ).json()
    [item] = roads["incidents"]
    assert item["id"] == str(pothole) and item["severity_band"] == "high"
    assert item["report_count"] == 1 and item["status"] == "VERIFIED"
    assert (
        abs(item["latitude"] - LAT) <= 0.00026 and round(item["latitude"] / 0.0005, 6).is_integer()
    )
    assert set(item) == {
        "id",
        "category",
        "report_category",
        "latitude",
        "longitude",
        "status",
        "report_count",
        "severity_band",
        "last_update",
    }
    wide = f"{LON - 0.05},{LAT - 0.05},{LON + 0.05},{LAT + 0.05}"
    zoomed_out = (await world.client.get("/api/v1/public/incidents", params={"bbox": wide})).json()
    assert zoomed_out["too_large"] is True and zoomed_out["incidents"] == []
    assert zoomed_out["use_instead"] == "/public/map/heatmap"
    assert (
        await world.client.get("/api/v1/public/incidents", params={"bbox": "1,2"})
    ).status_code == 422


async def test_detail_shows_only_public_things(
    world: World, published: list[dict[str, Any]]
) -> None:
    pothole = await _incident(world, IncidentCategory.POTHOLE, severity=0.6)
    reporter = await _citizen(world, age_days=30)
    reporter_id = await _user_id(world, reporter)
    shown, hidden = await _photo_report(world, pothole, reporter_id)
    neighbour = await _citizen(world, age_days=30)
    pressed = await world.client.post(
        f"/api/v1/incidents/{pothole}/me-too", json={"note": SECRET_REPORT}, headers=neighbour
    )
    assert pressed.status_code == 201

    operator = await world.token(UserRole.MUNICIPAL_OPERATOR)
    url = f"/api/v1/incidents/{pothole}/photos/{shown.id}/visibility"
    assert (
        await world.client.post(url, json={"public": True}, headers=operator)
    ).status_code == 403
    reviewer = await world.token(UserRole.MUNICIPAL_REVIEWER)
    marked = await world.client.post(
        url, json={"public": True, "reason": "No faces"}, headers=reviewer
    )
    assert marked.status_code == 200, marked.text
    stranger = await world.client.post(
        f"/api/v1/incidents/{pothole}/photos/{uuid.uuid4()}/visibility",
        json={"public": True},
        headers=reviewer,
    )
    assert stranger.status_code == 404
    inspector = (
        await world.client.get(f"/api/v1/incidents/{pothole}/inspector", headers=reviewer)
    ).json()
    flags = {
        p["media_asset_id"]: p["shown_publicly"] for r in inspector["reports"] for p in r["photos"]
    }
    assert flags == {str(shown.id): True, str(hidden.id): False}

    for text, public in ((PRIVATE_NOTE, False), (PUBLIC_NOTE, True)):
        note = await world.client.post(
            f"/api/v1/incidents/{pothole}/reporter-notes",
            json={"text": text, "public": public},
            headers=operator,
        )
        assert note.status_code == 201
    due = datetime.now(UTC) + timedelta(days=3)
    assigned = await world.client.post(
        f"/api/v1/incidents/{pothole}/assignment",
        json={"team": "Roads crew 2", "due_at": due.isoformat(), "notes": "Bring cold mix"},
        headers=operator,
    )
    assert assigned.status_code == 200, assigned.text

    response = await world.client.get(f"/api/v1/public/incidents/{pothole}")
    assert response.status_code == 200, response.text
    page = response.json()
    assert page["report_count"] == 3 and page["status"] == "ASSIGNED"
    assert [step["step"] for step in page["timeline"]][-2:] == ["acknowledged", "assigned"]
    assert page["due_at"] is not None and page["responsible_office"]["name"]
    assert page["public_notes"] == [{**page["public_notes"][0], "text": PUBLIC_NOTE}]
    assert [p["id"] for p in page["photos"]] == [str(shown.id)]
    assert page["photos"][0]["url"].startswith("http")
    summary = page["summary"]
    assert summary["kind"] == "auto-summary"
    assert "has 3 reports" in summary["text"] and "target date" in summary["text"]

    raw = json.dumps(page)
    for secret in (
        SECRET_REPORT,
        PRIVATE_NOTE,
        "Bring cold mix",
        "Roads crew 2",
        str(reporter_id),
        str(hidden.id),
        hidden.storage_key,
        "submitting_user",
        "reporter_id",
        "description",
        "observation_id",
    ):
        assert secret not in raw, secret

    unmarked = await world.client.post(url, json={"public": False}, headers=reviewer)
    assert unmarked.json()["shown_publicly"] is False
    again = (await world.client.get(f"/api/v1/public/incidents/{pothole}")).json()
    assert again["photos"] == []


async def test_hidden_or_dismissed_incidents_are_not_found(world: World) -> None:
    private = await _incident(world, IncidentCategory.POTHOLE, public=False)
    dismissed = await _incident(world, IncidentCategory.POTHOLE, status=IncidentStatus.DISMISSED)
    for incident in (private, dismissed, uuid.uuid4()):
        assert (await world.client.get(f"/api/v1/public/incidents/{incident}")).status_code == 404
