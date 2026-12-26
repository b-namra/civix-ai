# ruff: noqa: F811  (the `world` fixture is imported from the road-update tests)
"""An official area alert that ends, is cancelled or runs out stops showing as in force."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.account import report_updates
from app.alerts import engine
from app.alerts.push import LogPush
from app.api.main import app
from app.domain.enums import UserRole
from tests.integration.test_alerts import HOME, _setup, _subscribe  # noqa: F401
from tests.integration.test_area_alerts import URL, _body
from tests.integration.test_phase_d_gate import _citizen
from tests.integration.test_road_updates_api import World, world  # noqa: F401

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(60)]

SETTINGS = {
    "language": "en",
    "push_enabled": True,
    "alerts": {"road_reports": True, "official": True, "rain": True, "report_updates": True},
    "quiet_hours": None,
    "timezone": "UTC",
}


class Sink:
    def __init__(self) -> None:
        self.push = LogPush()
        self.events: list[dict[str, Any]] = []

    async def publish(self, event: dict[str, Any]) -> None:
        self.events.append(event)

    def updates(self) -> list[dict[str, Any]]:
        return [e for e in self.events if e.get("event") == "alert_update"]


@pytest.fixture
def sink(world: World) -> Any:
    found = Sink()
    app.dependency_overrides[report_updates.get_report_notifier] = lambda: (
        report_updates.ReportNotifier(found.push, found.publish)
    )
    yield found
    app.dependency_overrides.pop(report_updates.get_report_notifier, None)


async def _official(world: World, who: dict[str, str], state: str = "all") -> list[dict[str, Any]]:
    got = await world.client.get(f"/api/v1/alerts?state={state}", headers=who)
    assert got.status_code == 200, got.text
    return [a for a in got.json()["alerts"] if a["kind"] == "OFFICIAL"]


async def _sent(world: World, chief: dict[str, str], **extra: Any) -> str:
    made = await world.client.post(URL, json=_body(**extra), headers=chief)
    assert made.status_code == 201, made.text
    alert_id: str = made.json()["id"]
    sent = await world.client.post(f"{URL}/{alert_id}/send", json={}, headers=chief)
    assert sent.status_code == 200, sent.text
    return alert_id


async def test_ending_updates_every_copy_live_and_pushes_once(world: World, sink: Sink) -> None:
    near = await _citizen(world, age_days=30)
    later_off = await _citizen(world, age_days=30)
    for who in (near, later_off):
        await _subscribe(world, who, HOME)
    chief = await world.token(UserRole.MUNICIPAL_SUPERVISOR)
    alert_id = await _sent(world, chief)

    [copy] = await _official(world, near)
    state = copy["area_alert"]
    assert state["id"] == alert_id and state["status"] == "ACTIVE" and state["in_force"]
    assert state["label"] == {"en": "Active", "ne": "सक्रिय"}
    assert state["ended_at"] is None and state["ends_at"] == state["expires_at"]

    resent = await world.client.patch(
        f"{URL}/{alert_id}",
        json={"text": _body()["text"], "notify_again": True},
        headers=chief,
    )
    assert resent.status_code == 200, resent.text
    assert len(await _official(world, near)) == 2
    [newest] = await _official(world, near, "active")  # an older copy is not listed twice
    assert newest["data"]["version"] == 2 and newest["area_alert"]["version"] == 2

    # One person turns push off before the end: they see it end, but no push.
    off = SETTINGS | {"push_enabled": False}
    await world.client.put("/api/v1/me/notification-settings", json=off, headers=later_off)
    pushes_before = len(sink.push.sent)
    ended = await world.client.post(
        f"{URL}/{alert_id}/end", json={"reason": "Fixed"}, headers=chief
    )
    assert ended.status_code == 200 and ended.json()["status"] == "ENDED"

    updates = sink.updates()
    assert len(updates) == 4  # every copy: each person has the first and the resent one
    assert {u["alert"]["area_alert"]["status"] for u in updates} == {"ENDED"}
    assert all(u["alert"]["area_alert"]["in_force"] is False for u in updates)
    ends = sink.push.sent[pushes_before:]
    assert len(ends) == 1  # one push, for the newest copy of the one who allows pushes
    assert ends[0].title_en == "Ended: Water main burst"
    assert ends[0].data["replaces_alert_id"] == newest["id"]
    assert ends[0].data["status"] == "ENDED" and ends[0].data["area_alert_id"] == alert_id

    after = await _official(world, near)
    assert {a["area_alert"]["status"] for a in after} == {"ENDED"}
    assert all(a["area_alert"]["label"] == {"en": "Ended", "ne": "समाप्त"} for a in after)
    assert after[0]["area_alert"]["ended_at"] == after[0]["area_alert"]["ends_at"]
    assert await _official(world, near, "active") == []
    assert len(await _official(world, near, "ended")) == 2
    pushed = next(a for a in after if a["id"] == newest["id"])
    assert pushed["data"]["end_push"] == "LOGGED"
    read = await world.client.post(f"/api/v1/alerts/{newest['id']}/read", headers=near)
    assert read.json()["area_alert"]["status"] == "ENDED"
    assert (await world.client.get("/api/v1/alerts/official")).json() == []


async def test_a_run_out_alert_is_announced_once_without_a_push(world: World, sink: Sink) -> None:
    near = await _citizen(world, age_days=30)
    await _subscribe(world, near, HOME)
    chief = await world.token(UserRole.MUNICIPAL_SUPERVISOR)
    expires = datetime.now(UTC) + timedelta(hours=1)
    alert_id = await _sent(world, chief, expires_at=expires.isoformat())
    assert [a["area_alert"]["status"] for a in await _official(world, near, "active")] == ["ACTIVE"]

    job = Sink()
    early = await engine.run(world.factory, push=job.push, publish=job.publish)
    assert early.area_alerts_expired == 0 and job.updates() == []
    after = expires + timedelta(minutes=1)
    done = await engine.run(world.factory, push=job.push, publish=job.publish, now=after)
    assert done.area_alerts_expired == 1
    [update] = job.updates()
    assert update["alert"]["area_alert"]["status"] == "EXPIRED"
    assert update["alert"]["area_alert"]["label"]["en"] == "Ended"
    assert update["alert"]["area_alert"]["ended_at"].startswith(expires.isoformat()[:16])
    assert [m for m in job.push.sent if m.title_en.startswith("Ended")] == []
    again = await engine.run(world.factory, push=job.push, publish=job.publish, now=after)
    assert again.area_alerts_expired == 0 and len(job.updates()) == 1  # announced once

    # The real clock hasn't reached the end yet, so ask as the job would see it.
    [copy] = await _official(world, near)
    assert copy["area_alert"]["id"] == alert_id


async def test_a_cancelled_scheduled_alert_reached_no_one(world: World, sink: Sink) -> None:
    near = await _citizen(world, age_days=30)
    await _subscribe(world, near, HOME)
    chief = await world.token(UserRole.MUNICIPAL_SUPERVISOR)
    made = (await world.client.post(URL, json=_body(), headers=chief)).json()["id"]
    when = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    await world.client.post(f"{URL}/{made}/send", json={"send_at": when}, headers=chief)
    cancelled = await world.client.post(
        f"{URL}/{made}/end", json={"reason": "Not needed"}, headers=chief
    )
    assert cancelled.json()["status"] == "CANCELLED"
    assert sink.updates() == [] and await _official(world, near) == []
