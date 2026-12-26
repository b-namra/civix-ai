"""The public ward scoreboard counts public open issues and the median days to fix."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from app.domain.enums import IncidentStatus, PublicVisibilityState
from app.domain.models import Incident
from tests.integration.response_helpers import Response

PUBLIC = PublicVisibilityState.VERIFIED_PUBLIC


async def _board(flow: Response) -> dict[str, dict[str, Any]]:
    code = flow.city.municipality_id.hex
    response = await flow.city.client.get(f"/api/v1/public/wards/scoreboard?municipality={code}")
    assert response.status_code == 200, response.text
    return {w["ward_code"]: w for w in response.json()["wards"]}


async def _fixed_after(flow: Response, incident: Incident, days: float) -> None:
    now = datetime.now(UTC)
    await flow.set_status(
        incident,
        IncidentStatus.RESOLVED,
        public_visibility_status=PublicVisibilityState.RESOLVED_PUBLIC,
        first_seen_at=now - timedelta(days=days + 1),
        resolved_at=now - timedelta(days=1),
    )


async def test_scoreboard_counts_open_issues_and_median_days(flow: Response) -> None:
    await flow.ward("A", "Centre")
    await flow.ward("B", "North", around_north=2000)
    await flow.ward("C", "Empty", around_north=5000)

    open_one = await flow.new_incident(metres_north=0)
    open_two = await flow.new_incident(metres_north=100)
    quick = await flow.new_incident(metres_north=200)
    slow = await flow.new_incident(metres_north=-100)
    private = await flow.new_incident(metres_north=-200)
    dismissed = await flow.new_incident(metres_north=-250)
    in_b = await flow.new_incident(metres_north=2000)
    outside = await flow.new_incident(metres_north=8000)

    for incident in (open_two, open_one, outside):
        await flow.set_status(incident, incident.status, public_visibility_status=PUBLIC)
    await flow.set_status(dismissed, IncidentStatus.DISMISSED, public_visibility_status=PUBLIC)
    for incident, days in ((quick, 4), (slow, 10), (in_b, 2)):
        await _fixed_after(flow, incident, days)
    assert private.id  # left at its private default

    board = await _board(flow)
    assert set(board) == {"A", "B", "C"}
    assert (board["A"]["open_issues"], board["A"]["fixed_issues"]) == (2, 2)
    assert board["A"]["median_days_to_fix"] == 7.0  # between 4 and 10
    assert (board["B"]["open_issues"], board["B"]["median_days_to_fix"]) == (0, 2.0)
    assert (board["C"]["open_issues"], board["C"]["median_days_to_fix"]) == (0, None)
    assert board["A"]["ward_name"] == "Centre"


async def test_reopening_takes_an_incident_out_of_the_median(flow: Response) -> None:
    await flow.ward("A")
    incident = await flow.new_incident()
    await _fixed_after(flow, incident, 5)
    assert (await _board(flow))["A"]["median_days_to_fix"] == 5.0
    await flow.set_status(
        incident,
        IncidentStatus.REOPENED,
        public_visibility_status=PUBLIC,
        resolved_at=None,
    )
    ward = (await _board(flow))["A"]
    assert (ward["open_issues"], ward["fixed_issues"], ward["median_days_to_fix"]) == (1, 0, None)


async def test_the_scoreboard_needs_no_login(flow: Response) -> None:
    from app.api.main import app
    from app.security.auth import get_principal

    app.dependency_overrides.pop(get_principal, None)
    code = flow.city.municipality_id.hex
    response = await flow.city.client.get(f"/api/v1/public/wards/scoreboard?municipality={code}")
    assert response.status_code == 200
    assert response.json()["wards"] == []
