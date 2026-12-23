# ruff: noqa: F811  (the `world` fixture is imported from the road-update tests)
"""The staff queue, dashboard, inspector, and rejecting with a reason."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import Point

from app.domain.enums import IncidentCategory, IncidentStatus, PublicVisibilityState, UserRole
from app.domain.models import Incident
from tests.integration.test_alerts import _alerts
from tests.integration.test_phase_d_gate import _citizen
from tests.integration.test_report_assist import published  # noqa: F401
from tests.integration.test_road_updates_api import World, world  # noqa: F401
from tests.unit.test_road_network import LAT

pytestmark = pytest.mark.asyncio


async def _incident(
    world: World,
    category: IncidentCategory,
    *,
    status: IncidentStatus = IncidentStatus.VERIFIED,
    severity: float = 0.5,
    hours_ago: float = 1,
    municipality: str = "A",
    public: bool = True,
    team: str | None = None,
) -> uuid.UUID:
    async with world.factory() as db:
        row = Incident(
            id=uuid.uuid4(),
            municipality_id=await world.municipality(municipality),
            canonical_category=category,
            location=from_shape(Point(85.303, LAT), srid=4326),
            status=status,
            severity_score=severity,
            priority_score=severity,
            first_seen_at=datetime.now(UTC) - timedelta(hours=hours_ago),
            public_visibility_status=(
                PublicVisibilityState.VERIFIED_PUBLIC
                if public
                else PublicVisibilityState.PRIVATE_REVIEW
            ),
            observation_count=1,
            assigned_entity=team,
        )
        db.add(row)
        await db.commit()
        return row.id


async def test_queue_filters_sorts_and_counts(world: World) -> None:
    late = await _incident(
        world,
        IncidentCategory.GARBAGE,
        status=IncidentStatus.UNVERIFIED,
        severity=0.9,
        hours_ago=50,
    )
    fresh = await _incident(world, IncidentCategory.POTHOLE, severity=0.6, team="Roads crew 2")
    await _incident(world, IncidentCategory.POTHOLE, status=IncidentStatus.DISMISSED)
    await _incident(world, IncidentCategory.GARBAGE, municipality="B")
    staff = await world.token(UserRole.MUNICIPAL_VIEWER)

    async def ids(**params: Any) -> list[str]:
        response = await world.client.get("/api/v1/staff/queue", params=params, headers=staff)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["total"] == len(body["items"])
        return [item["id"] for item in body["items"]]

    assert await ids() == [str(late), str(fresh)]  # priority
    assert await ids(sort="oldest") == [str(late), str(fresh)]
    assert await ids(sort="newest") == [str(fresh), str(late)]
    assert await ids(category="garbage") == [str(late)]
    assert await ids(overdue="true") == [str(late)]
    assert await ids(needs_review="true") == [str(late)]
    assert await ids(team="Roads crew 2") == [str(fresh)]
    assert await ids(status="DISMISSED") != []
    first = (await world.client.get("/api/v1/staff/queue", headers=staff)).json()["items"][0]
    assert first["sla"]["state"] == "OVERDUE" and first["sla"]["target_hours"] == 24
    assert first["needs_review"] and first["report_category"] == "garbage"
    citizen = await _citizen(world, age_days=30)
    assert (await world.client.get("/api/v1/staff/queue", headers=citizen)).status_code == 403

    summary = (await world.client.get("/api/v1/staff/dashboard", headers=staff)).json()
    assert summary["open_total"] == 2 and summary["overdue"] == 1
    assert summary["needs_review"] == 1 and summary["new_24h"] == 3
    assert summary["open_by_status"] == {"UNVERIFIED": 1, "VERIFIED": 1}


async def test_reject_closes_hides_and_tells_the_reporter(
    world: World, published: list[dict[str, Any]]
) -> None:
    pothole = await _incident(world, IncidentCategory.POTHOLE)
    me = await _citizen(world, age_days=30)
    pressed = await world.client.post(f"/api/v1/incidents/{pothole}/me-too", json={}, headers=me)
    observation_id = pressed.json()["observation_id"]
    url = f"/api/v1/incidents/{pothole}/reject"
    body = {"reason_code": "ALREADY_FIXED", "reason": "The ward crew filled it on Monday."}

    viewer = await world.token(UserRole.MUNICIPAL_VIEWER)
    assert (await world.client.post(url, json=body, headers=viewer)).status_code == 403
    reviewer = await world.token(UserRole.MUNICIPAL_REVIEWER)
    short = await world.client.post(url, json={**body, "reason": "no"}, headers=reviewer)
    assert short.status_code == 422

    inspected = await world.client.get(f"/api/v1/incidents/{pothole}/inspector", headers=viewer)
    assert inspected.status_code == 200, inspected.text
    view = inspected.json()
    assert [r["via"] for r in view["reports"]] == ["ME_TOO"]
    assert view["photos_shown"] is False and view["ai"]["predicted_category"] is None
    assert view["incident"]["sla"]["state"] == "ON_TIME"

    done = await world.client.post(url, json=body, headers=reviewer)
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "DISMISSED" and done.json()["reporters_notified"] == 1
    again = await world.client.post(url, json=body, headers=reviewer)
    assert again.status_code == 409
    assert (await world.client.get(f"/api/v1/public/incident/{pothole}")).status_code == 404
    async with world.factory() as db:
        row = await db.get(Incident, pothole)
        assert row is not None and row.public_visibility_status is PublicVisibilityState.SUPPRESSED

    [alert] = (await _alerts(world, me))["alerts"]
    assert alert["kind"] == "REPORT_UPDATE" and alert["data"]["update"] == "REJECTED"
    assert "Already fixed. The ward crew filled it on Monday." in alert["body"]["en"]
    steps = (
        await world.client.get(f"/api/v1/observations/mine/{observation_id}/timeline", headers=me)
    ).json()["steps"]
    assert steps[-1] == {
        **steps[-1],
        "type": "rejected",
        "note": "The ward crew filled it on Monday.",
        "status": "DISMISSED",
    }
