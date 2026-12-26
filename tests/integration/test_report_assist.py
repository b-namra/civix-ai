# ruff: noqa: F811  (the `world` fixture is imported from the road-update tests)
"""Similar problems before reporting, "me too", the report timeline and notes to reporters."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import Point

from app.account import report_updates
from app.alerts.push import LogPush
from app.api.main import app
from app.domain.enums import IncidentCategory, IncidentStatus, PublicVisibilityState, UserRole
from app.domain.models import Incident
from tests.integration.test_alerts import _alerts
from tests.integration.test_phase_d_gate import _citizen
from tests.integration.test_road_updates_api import World, world  # noqa: F401
from tests.unit.test_road_network import LAT

pytestmark = pytest.mark.asyncio

LON = 85.303
M = 1 / 111_000  # about one metre of latitude


async def _incident(
    world: World,
    category: IncidentCategory,
    north_m: float,
    *,
    status: IncidentStatus = IncidentStatus.VERIFIED,
    public: bool = True,
) -> uuid.UUID:
    async with world.factory() as db:
        row = Incident(
            id=uuid.uuid4(),
            municipality_id=await world.municipality("A"),
            canonical_category=category,
            location=from_shape(Point(LON, LAT + north_m * M), srid=4326),
            status=status,
            public_visibility_status=(
                PublicVisibilityState.VERIFIED_PUBLIC
                if public
                else PublicVisibilityState.PRIVATE_REVIEW
            ),
            observation_count=1,
        )
        db.add(row)
        await db.commit()
        return row.id


@pytest.fixture
def published(world: World) -> Any:
    """Record what reporters would get live, and use the log push."""
    sent: list[dict[str, Any]] = []

    async def publish(event: dict[str, Any]) -> None:
        sent.append(event)

    app.dependency_overrides[report_updates.get_report_notifier] = lambda: (
        report_updates.ReportNotifier(LogPush(), publish)
    )
    yield sent
    app.dependency_overrides.pop(report_updates.get_report_notifier, None)


async def test_similar_lists_open_public_problems_same_category_first(world: World) -> None:
    garbage = await _incident(world, IncidentCategory.GARBAGE, 10)
    pothole = await _incident(world, IncidentCategory.POTHOLE, 60)
    await _incident(world, IncidentCategory.POTHOLE, 20, status=IncidentStatus.DISMISSED)
    await _incident(world, IncidentCategory.POTHOLE, 15, public=False)
    await _incident(world, IncidentCategory.POTHOLE, 900)  # outside the radius

    found = await world.client.get(
        "/api/v1/reports/similar", params={"lat": LAT, "lon": LON, "category": "road_damage"}
    )
    assert found.status_code == 200, found.text
    body = found.json()
    assert [i["id"] for i in body["incidents"]] == [str(pothole), str(garbage)]
    first = body["incidents"][0]
    assert first["same_category"] and 55 < first["distance_m"] < 65
    assert first["you_reported"] is False and body["suggest_me_too"] is True
    assert (
        await world.client.get(
            "/api/v1/reports/similar", params={"lat": LAT, "lon": LON, "category": "volcano"}
        )
    ).status_code == 422


async def test_me_too_counts_once_per_person(world: World) -> None:
    pothole = await _incident(world, IncidentCategory.POTHOLE, 30)
    me = await _citizen(world, age_days=30)
    url = f"/api/v1/incidents/{pothole}/me-too"

    first = await world.client.post(url, json={"latitude": LAT, "longitude": LON}, headers=me)
    assert first.status_code == 201, first.text
    assert first.json()["report_count"] == 2 and first.json()["duplicate"] is False
    again = await world.client.post(url, json={}, headers=me)
    assert again.status_code == 200
    assert again.json() == {**first.json(), "duplicate": True}

    other = await _citizen(world, age_days=30)
    far = await world.client.post(
        url, json={"latitude": LAT + 0.05, "longitude": LON}, headers=other
    )
    assert far.status_code == 422 and far.json()["detail"]["code"] == "TOO_FAR"
    closed = await _incident(world, IncidentCategory.POTHOLE, 40, status=IncidentStatus.RESOLVED)
    gone = await world.client.post(f"/api/v1/incidents/{closed}/me-too", json={}, headers=other)
    assert gone.status_code == 409
    hidden = await _incident(world, IncidentCategory.POTHOLE, 50, public=False)
    unseen = await world.client.post(f"/api/v1/incidents/{hidden}/me-too", json={}, headers=other)
    assert unseen.status_code == 404

    similar = await world.client.get(
        "/api/v1/reports/similar",
        params={"lat": LAT, "lon": LON, "category": "road_damage"},
        headers=me,
    )
    [listed] = [i for i in similar.json()["incidents"] if i["id"] == str(pothole)]
    assert listed["you_reported"] and listed["report_count"] == 2
    mine = (await world.client.get("/api/v1/observations/mine", headers=me)).json()
    assert [r["via"] for r in mine] == ["ME_TOO"]
    async with world.factory() as db:
        row = await db.get(Incident, pothole)
        assert row is not None and row.observation_count == 2


async def test_notes_reach_the_reporters_timeline_and_alerts(
    world: World, published: list[dict[str, Any]]
) -> None:
    pothole = await _incident(world, IncidentCategory.POTHOLE, 30)
    me = await _citizen(world, age_days=30)
    pressed = await world.client.post(f"/api/v1/incidents/{pothole}/me-too", json={}, headers=me)
    observation_id = pressed.json()["observation_id"]

    citizen_note = await world.client.post(
        f"/api/v1/incidents/{pothole}/reporter-notes", json={"text": "hi"}, headers=me
    )
    assert citizen_note.status_code == 403
    officer = await world.token(UserRole.MUNICIPAL_OPERATOR)
    note = await world.client.post(
        f"/api/v1/incidents/{pothole}/reporter-notes",
        json={"text": "A crew is booked for Friday."},
        headers=officer,
    )
    assert note.status_code == 201, note.text
    assert note.json()["reporters_notified"] == 1
    [alert] = (await _alerts(world, me))["alerts"]
    assert (
        alert["kind"] == "REPORT_UPDATE" and alert["body"]["en"] == "A crew is booked for Friday."
    )
    assert alert["data"]["incident_id"] == str(pothole) and alert["push_status"] == "LOGGED"
    assert len(published) == 1

    timeline = await world.client.get(
        f"/api/v1/observations/mine/{observation_id}/timeline", headers=me
    )
    assert timeline.status_code == 200, timeline.text
    steps = timeline.json()["steps"]
    assert [s["type"] for s in steps] == ["received", "me_too", "note"]
    assert steps[-1]["note"] == "A crew is booked for Friday."
    stranger = await _citizen(world, age_days=30)
    assert (
        await world.client.get(
            f"/api/v1/observations/mine/{observation_id}/timeline", headers=stranger
        )
    ).status_code == 404
