# ruff: noqa: F811  (the `world` fixture is imported from the road-update tests)
"""The staff live stream: incident changes and closures, scoped to the caller."""

from __future__ import annotations

from typing import Any

import pytest

from app.api.main import app
from app.api.routes import staff_events
from app.domain.enums import IncidentCategory, UserRole
from tests.integration.test_phase_d_gate import _citizen
from tests.integration.test_report_assist import published  # noqa: F401
from tests.integration.test_road_updates_api import World, _closure, _main, world  # noqa: F401
from tests.integration.test_staff_work import _incident

pytestmark = pytest.mark.asyncio


async def _recent(world: World, headers: dict[str, str], **params: Any) -> dict[str, Any]:
    response = await world.client.get("/api/v1/staff/events/recent", params=params, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


async def _changes(world: World) -> tuple[str, str]:
    """A "me too", a reject and a closure in municipality A; a "me too" in B."""
    pothole = await _incident(world, IncidentCategory.POTHOLE)
    elsewhere = await _incident(world, IncidentCategory.GARBAGE, municipality="B")
    me = await _citizen(world, age_days=30)
    await world.client.post(f"/api/v1/incidents/{pothole}/me-too", json={}, headers=me)
    await world.client.post(f"/api/v1/incidents/{elsewhere}/me-too", json={}, headers=me)
    reviewer = await world.token(UserRole.MUNICIPAL_REVIEWER)
    rejected = await world.client.post(
        f"/api/v1/incidents/{pothole}/reject",
        json={"reason_code": "DUPLICATE", "reason": "Same as the one next door."},
        headers=reviewer,
    )
    assert rejected.status_code == 200, rejected.text
    operator = await world.token(UserRole.MUNICIPAL_OPERATOR)
    _, _, bc, _ = _main()
    closure = await world.client.post(
        "/api/v1/official/road-updates", json=_closure(bc), headers=operator
    )
    assert closure.status_code in (200, 201), closure.text
    return str(pothole), str(elsewhere)


async def test_recent_events_are_scoped_and_carry_on_from_a_cursor(
    world: World, published: list[dict[str, Any]]
) -> None:
    staff = await world.token(UserRole.MUNICIPAL_VIEWER)
    before = (await _recent(world, staff))["cursor"]
    pothole, elsewhere = await _changes(world)

    body = await _recent(world, staff, after=before)
    names = [(e["event"], e["data"].get("incident", {}).get("id")) for e in body["events"]]
    assert ("incident.reported", pothole) in names
    assert ("incident.closed", pothole) in names
    assert any(name == "closure.created" for name, _ in names)
    assert all(incident != elsewhere for _, incident in names)  # another municipality
    closed = next(e["data"] for e in body["events"] if e["event"] == "incident.closed")
    assert closed["details"] == {"reason_code": "DUPLICATE"}
    assert closed["incident"]["status"] == "DISMISSED"
    assert "explanation" not in closed and "actor" not in closed

    assert (await _recent(world, staff, after=body["cursor"]))["events"] == []
    away = await _recent(world, staff, after=before, bbox="80.0,28.0,80.1,28.1")
    assert [e for e in away["events"] if e["event"].startswith("incident.")] == []

    citizen = await _citizen(world, age_days=30)
    assert (
        await world.client.get("/api/v1/staff/events/recent", headers=citizen)
    ).status_code == 403
    assert (await world.client.get("/api/v1/staff/events")).status_code == 401


async def test_the_stream_sends_what_changed_since_the_last_event(
    world: World, published: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(staff_events, "POLL_SECONDS", 0.1)
    app.dependency_overrides[staff_events.get_stream_factory] = lambda: world.factory
    try:
        staff = await world.token(UserRole.MUNICIPAL_SUPERVISOR)
        before = (await _recent(world, staff))["cursor"]
        pothole, _ = await _changes(world)
        response = await world.client.get(
            "/api/v1/staff/events",
            params={"max_seconds": 1},
            headers={**staff, "Last-Event-ID": before},
        )
    finally:
        app.dependency_overrides.pop(staff_events.get_stream_factory, None)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    text = response.text
    assert "event: ready" in text and "event: incident.closed" in text
    assert "event: closure.created" in text and pothole in text
