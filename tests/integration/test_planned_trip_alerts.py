# ruff: noqa: F811  (the `world` fixture is imported from the road-update tests)
"""Planned trips end to end: saved once, alerted around the usual departure, with
the extra time of the route around the problem, once per departure and status."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from app.alerts import engine, live
from app.alerts.live import AlertHub
from app.alerts.planned import live_planner
from app.domain.enums import UserRole
from app.routing.osm_network import stretch_id
from tests.integration.test_alerts import _alerts, _assessment, _subscribe
from tests.integration.test_phase_d_gate import _citizen
from tests.integration.test_road_updates_api import World, _closure, world  # noqa: F401
from tests.unit.test_road_network import LAT

pytestmark = pytest.mark.asyncio

AB, BC, CD = stretch_id([1, 2]), stretch_id([2, 3]), stretch_id([3, 4])
KTM = ZoneInfo("Asia/Kathmandu")


@pytest.fixture(autouse=True)
def _setup(monkeypatch: pytest.MonkeyPatch) -> AlertHub:
    from app.infrastructure.config import settings

    monkeypatch.setattr(settings, "trusted_proxy_hops", 1)
    hub = AlertHub()
    monkeypatch.setattr(live, "_hub", hub)
    return hub


def _plan(departs: datetime, **extra: Any) -> dict[str, Any]:
    return {
        "kind": "PLANNED",
        "name": "Office",
        "plan": {
            "origin": {"lat": LAT, "lon": 85.3005},
            "destination": {"lat": LAT, "lon": 85.3055},
            "vehicle": "CAR",
            "departs_at": departs.astimezone(KTM).strftime("%H:%M"),
            "before_minutes": 60,
            "after_minutes": 30,
            **extra,
        },
    }


def _soon() -> datetime:
    """A departure 30 minutes from now, to the minute, so its window is open now."""
    return (datetime.now(UTC) + timedelta(minutes=30)).replace(second=0, microsecond=0)


async def test_a_closure_on_the_route_alerts_once_with_the_extra_time(world: World) -> None:
    follower = await _citizen(world, age_days=30)
    sub = await _subscribe(world, follower, _plan(_soon()))
    assert sub["kind"] == "PLANNED" and sub["expires_at"] is None  # kept until removed
    assert sub["plan"]["normal_duration_seconds"] > 0 and sub["stretches"] == 3

    officer = await world.token(UserRole.MUNICIPAL_OPERATOR)
    created = await world.client.post(
        "/api/v1/official/road-updates", json=_closure(BC), headers=officer
    )
    assert created.status_code == 201, created.text
    outcome = await engine.run(world.factory, planner=live_planner())
    assert (outcome.planned, outcome.created) == (1, 1)

    [alert] = (await _alerts(world, follower))["alerts"]
    assert (alert["status"], alert["source"], alert["stretch_id"]) == ("CLOSED", "OFFICIAL", BC)
    data = alert["data"]
    assert data["trip"] == "PLANNED" and data["affected_stretches"] == [BC]
    assert data["reroute_found"] is True
    assert data["delay_seconds"] > 0  # round by North Lane
    assert data["delay_seconds"] == pytest.approx(
        data["reroute_duration_seconds"] - data["normal_duration_seconds"], abs=0.2
    )
    assert "longer than usual" in alert["body"]["en"]
    assert "Your usual departure is" in alert["body"]["en"]

    again = await engine.run(world.factory, planner=live_planner())
    assert again.created == 0  # the same departure hears it once


async def test_nothing_outside_the_window_and_old_verdicts_have_faded(world: World) -> None:
    follower = await _citizen(world, age_days=30)
    later = datetime.now(UTC) + timedelta(hours=5)  # its window opens in 4 hours
    await _subscribe(world, follower, _plan(later))
    now = datetime.now(UTC)
    await _assessment(world, BC, "LIKELY_BLOCKED", now - timedelta(minutes=1))
    assert (await engine.run(world.factory, now=now)).created == 0  # not this trip's time

    # In the window, a verdict from 7 hours ago no longer counts...
    other = await _citizen(world, age_days=30)
    await _subscribe(world, other, _plan(_soon()))
    await _assessment(world, CD, "LIKELY_BLOCKED", now - timedelta(hours=7))
    await _assessment(world, AB, "OPEN", now - timedelta(minutes=2))
    outcome = await engine.run(world.factory, now=now)
    [alert] = (await _alerts(world, other))["alerts"]  # ...but the fresh one on BC does
    assert alert["data"]["affected_stretches"] == [BC]
    assert (await _alerts(world, follower))["alerts"] == []
    assert outcome.planned == 1


async def test_reports_then_a_closure_alert_once_each(world: World) -> None:
    follower = await _citizen(world, age_days=30)
    await _subscribe(world, follower, _plan(_soon()))
    now = datetime.now(UTC)
    await _assessment(world, BC, "LIKELY_BLOCKED", now - timedelta(minutes=1))
    first = await engine.run(world.factory, now=now, planner=live_planner())
    assert first.planned == 1
    [reported] = (await _alerts(world, follower))["alerts"]
    assert reported["status"] == "LIKELY_BLOCKED" and reported["source"] == "CITIZEN_REPORTS"
    assert "not an official closure" in reported["body"]["en"]

    assert (await engine.run(world.factory, now=now + timedelta(minutes=1))).created == 0
    await _assessment(world, BC, "CLOSED", now + timedelta(minutes=2))
    worse = await engine.run(world.factory, now=now + timedelta(minutes=3))
    assert worse.planned == 1
    statuses = [a["status"] for a in (await _alerts(world, follower))["alerts"]]
    assert statuses == ["CLOSED", "LIKELY_BLOCKED"]


async def test_a_planned_trip_is_checked_on_save(world: World) -> None:
    follower = await _citizen(world, age_days=30)
    bad = _plan(_soon())
    bad["plan"]["departs_at"] = "25:00"
    response = await world.client.post("/api/v1/alerts/subscriptions", json=bad, headers=follower)
    assert response.status_code == 422
    missing = {"kind": "PLANNED", "name": "Office"}
    response = await world.client.post(
        "/api/v1/alerts/subscriptions", json=missing, headers=follower
    )
    assert response.status_code == 422
    far = _plan(_soon())
    far["plan"]["origin"] = {"lat": 27.0, "lon": 84.0}
    response = await world.client.post("/api/v1/alerts/subscriptions", json=far, headers=follower)
    assert response.status_code == 422  # no mapped road near the origin
