"""A citizen sees only their own reports, with the state of the incident behind each."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from app.api.main import app
from app.domain.enums import IncidentStatus, UserRole
from app.security.auth import get_principal
from app.security.rbac import Principal
from tests.integration.response_helpers import Response


async def _mine(flow: Response) -> list[dict[str, Any]]:
    flow.city.act_as(UserRole.CITIZEN)
    response = await flow.city.client.get("/api/v1/observations/mine")
    assert response.status_code == 200, response.text
    return response.json()


async def test_a_new_report_has_no_incident_until_it_is_processed(flow: Response) -> None:
    observation_id, _ = await flow.city.submit()
    [report] = await _mine(flow)
    assert report["observation_id"] == str(observation_id)
    assert (report["category"], report["incident"]) == ("POTHOLE", None)
    assert report["client_id"] is None  # this test report sent no source_id


async def test_report_follows_its_incident_through_resolution(flow: Response) -> None:
    incident = await flow.in_progress()
    [report] = await _mine(flow)
    assert report["incident"]["status"] == "IN_PROGRESS"
    assert report["incident"]["can_respond"] is False

    await flow.resolve(incident)
    [report] = await _mine(flow)
    view = report["incident"]
    assert (view["status"], view["can_respond"], view["confirmed_by_reporter"]) == (
        "RESOLVED",
        True,
        False,
    )
    assert view["resolution"]["note"] == "filled and levelled"
    assert view["resolution"]["after_photo_recorded"] is True
    until = datetime.fromisoformat(view["respond_until"])
    assert timedelta(days=6) < until - datetime.now(UTC) <= timedelta(days=7)

    confirmed = await flow.city.client.post(
        f"/api/v1/incidents/{incident.id}/reporter-response", json={"answer": "CONFIRMED"}
    )
    assert confirmed.status_code == 200
    [report] = await _mine(flow)
    assert report["incident"]["confirmed_by_reporter"] is True
    assert report["incident"]["can_respond"] is False


async def test_the_window_closes_after_seven_days(flow: Response) -> None:
    incident = await flow.resolved()
    await flow.set_status(
        incident, IncidentStatus.RESOLVED, resolved_at=datetime.now(UTC) - timedelta(days=8)
    )
    [report] = await _mine(flow)
    assert report["incident"]["can_respond"] is False


async def test_nobody_sees_someone_elses_reports(flow: Response) -> None:
    await flow.city.submit()
    stranger = Principal(
        user_id=uuid.uuid4(), role=UserRole.CITIZEN, municipality_id=flow.city.municipality_id
    )
    app.dependency_overrides[get_principal] = lambda: stranger
    response = await flow.city.client.get("/api/v1/observations/mine")
    assert (response.status_code, response.json()) == (200, [])
