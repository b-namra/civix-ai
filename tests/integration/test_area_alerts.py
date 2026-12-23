# ruff: noqa: F811  (the `world` fixture is imported from the road-update tests)
"""Official area alerts: compose, preview with reach, send, edit, schedule, end."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select

from app.alerts import engine
from app.alerts.area_models import AreaAlert
from app.alerts.push import LogPush
from app.domain.enums import IncidentCategory, UserRole
from tests.integration.test_alerts import HOME, _alerts, _setup, _subscribe  # noqa: F401
from tests.integration.test_phase_d_gate import _citizen
from tests.integration.test_report_assist import published  # noqa: F401
from tests.integration.test_road_updates_api import World, world  # noqa: F401
from tests.integration.test_staff_work import _incident
from tests.unit.test_road_network import LAT

pytestmark = pytest.mark.asyncio

URL = "/api/v1/official/area-alerts"


def _body(**extra: Any) -> dict[str, Any]:
    return {
        "area": {"kind": "RADIUS", "lat": LAT, "lon": 85.303, "radius_m": 300, "name": "Old town"},
        "text": {
            "en": {"headline": "Water main burst", "body": "Avoid the old town until evening."},
            "ne": {"headline": "खानेपानी पाइप फुट्यो", "body": "बेलुकासम्म पुरानो बजार नजानुहोस्।"},
        },
        "severity": "Severe",
        "urgency": "Immediate",
        "expires_at": (datetime.now(UTC) + timedelta(hours=6)).isoformat(),
        **extra,
    }


async def _people(world: World) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    """Two subscribers near the alert (one with official alerts off), one with none."""
    near, other, quiet = [await _citizen(world, age_days=30) for _ in range(3)]
    await _subscribe(world, near, HOME)
    await _subscribe(world, quiet, HOME)
    settings = {
        "language": "en",
        "push_enabled": True,
        "alerts": {"road_reports": True, "official": False, "rain": True, "report_updates": True},
        "quiet_hours": None,
        "timezone": "UTC",
    }
    await world.client.put("/api/v1/me/notification-settings", json=settings, headers=quiet)
    return near, other, quiet


def _official(alerts: dict[str, Any]) -> list[dict[str, Any]]:
    return [a for a in alerts["alerts"] if a["kind"] == "OFFICIAL"]


async def test_compose_preview_send_edit_and_end(
    world: World, published: list[dict[str, Any]]
) -> None:
    near, far, quiet = await _people(world)
    operator = await world.token(UserRole.MUNICIPAL_OPERATOR)
    made = await world.client.post(URL, json=_body(), headers=operator)
    assert made.status_code == 201, made.text
    alert_id = made.json()["id"]
    assert made.json()["status"] == "DRAFT"

    preview = (await world.client.get(f"{URL}/{alert_id}/preview", headers=operator)).json()
    assert preview["reach"] == {
        "people": 2,
        "people_with_push": 0,
        "official_alerts_off": 1,
        "will_receive": 1,
    }
    xml = preview["cap_xml"]
    assert "<cap:language>en</cap:language>" in xml or ">en<" in xml
    assert "खानेपानी पाइप फुट्यो" in xml and "0.300" in xml

    assert (
        await world.client.post(f"{URL}/{alert_id}/send", json={}, headers=operator)
    ).status_code == 403
    chief = await world.token(UserRole.MUNICIPAL_SUPERVISOR)
    sent = await world.client.post(f"{URL}/{alert_id}/send", json={}, headers=chief)
    assert sent.status_code == 200, sent.text
    assert sent.json()["status"] == "SENT" and sent.json()["delivery"]["filed"] == 1
    [got] = _official(await _alerts(world, near))
    assert got["title"] == {"en": "Water main burst", "ne": "खानेपानी पाइप फुट्यो"}
    assert got["push_status"] == "LOGGED" and got["source"] == "OFFICIAL"
    assert (
        _official(await _alerts(world, far)) == [] and _official(await _alerts(world, quiet)) == []
    )

    public = (await world.client.get("/api/v1/alerts/official")).json()
    assert [a["id"] for a in public] == [alert_id]
    feed = (await world.client.get("/api/v1/alerts/cap.xml")).text
    assert f"civix-area-{alert_id}-v1" in feed

    moved = await world.client.patch(
        f"{URL}/{alert_id}", json={"area": _body()["area"]}, headers=chief
    )
    assert moved.status_code == 409  # a sent alert's area stays
    edited = await world.client.patch(
        f"{URL}/{alert_id}",
        json={
            "text": {
                "en": {
                    "headline": "Water main repaired soon",
                    "body": "Crews expect to finish by 6.",
                },
                "ne": {"headline": "पाइप चाँडै मर्मत हुन्छ", "body": "६ बजेसम्म काम सकिन्छ।"},
            },
            "notify_again": True,
        },
        headers=chief,
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["version"] == 2
    assert len(_official(await _alerts(world, near))) == 2

    ended = await world.client.post(
        f"{URL}/{alert_id}/end", json={"reason": "Fixed"}, headers=chief
    )
    assert ended.status_code == 200 and ended.json()["status"] == "ENDED"
    assert (await world.client.get("/api/v1/alerts/official")).json() == []
    assert f"civix-area-{alert_id}" not in (await world.client.get("/api/v1/alerts/cap.xml")).text
    again = await world.client.post(
        f"{URL}/{alert_id}/end", json={"reason": "Fixed"}, headers=chief
    )
    assert again.status_code == 409


async def test_scheduled_alerts_go_out_on_time_or_can_be_cancelled(world: World) -> None:
    near, _, _ = await _people(world)
    chief = await world.token(UserRole.MUNICIPAL_SUPERVISOR)
    later = datetime.now(UTC) + timedelta(hours=1)
    first = (await world.client.post(URL, json=_body(), headers=chief)).json()["id"]
    second = (await world.client.post(URL, json=_body(), headers=chief)).json()["id"]
    for alert_id in (first, second):
        scheduled = await world.client.post(
            f"{URL}/{alert_id}/send", json={"send_at": later.isoformat()}, headers=chief
        )
        assert scheduled.json()["status"] == "SCHEDULED"
    cancelled = await world.client.post(
        f"{URL}/{second}/end", json={"reason": "Not needed"}, headers=chief
    )
    assert cancelled.json()["status"] == "CANCELLED"
    early = await engine.run(world.factory, push=LogPush())
    assert early.area_alerts_sent == 0
    done = await engine.run(world.factory, push=LogPush(), now=later + timedelta(minutes=1))
    assert done.area_alerts_sent == 1
    async with world.factory() as db:
        statuses = dict((await db.execute(select(AreaAlert.id, AreaAlert.status))).all())
    assert {str(k): v for k, v in statuses.items()} == {first: "SENT", second: "CANCELLED"}
    assert len(_official(await _alerts(world, near))) == 1


async def test_areas_are_checked_and_both_languages_are_required(world: World) -> None:
    operator = await world.token(UserRole.MUNICIPAL_OPERATOR)
    bowtie = {
        "kind": "POLYGON",
        "coordinates": [[85.30, 27.70], [85.31, 27.71], [85.31, 27.70], [85.30, 27.71]],
    }
    assert (
        await world.client.post(URL, json=_body(area=bowtie), headers=operator)
    ).status_code == 422
    ward = {"kind": "WARD", "ward": "99"}
    assert (
        await world.client.post(URL, json=_body(area=ward), headers=operator)
    ).status_code == 404
    english_only = _body()
    del english_only["text"]["ne"]
    assert (await world.client.post(URL, json=english_only, headers=operator)).status_code == 422
    square = {
        "kind": "POLYGON",
        "coordinates": [[85.30, 27.70], [85.31, 27.70], [85.31, 27.71], [85.30, 27.71]],
    }
    ok = await world.client.post(URL, json=_body(area=square), headers=operator)
    assert ok.status_code == 201, ok.text
    preview = await world.client.post(f"{URL}/preview", json=_body(area=square), headers=operator)
    assert "<cap:polygon>" in preview.json()["cap_xml"] or "polygon" in preview.json()["cap_xml"]
    citizen = await _citizen(world, age_days=30)
    assert (await world.client.post(URL, json=_body(), headers=citizen)).status_code == 403


async def test_alert_and_closure_drafts_from_an_incident(world: World) -> None:
    incident = await _incident(world, IncidentCategory.FALLEN_TREE, severity=0.8)
    operator = await world.token(UserRole.MUNICIPAL_OPERATOR)
    draft = await world.client.post(f"/api/v1/incidents/{incident}/area-alert", headers=operator)
    assert draft.status_code == 201, draft.text
    body = draft.json()
    assert body["status"] == "DRAFT" and body["incident_id"] == str(incident)
    assert body["area"]["kind"] == "RADIUS" and body["area"]["radius_m"] == 500
    assert body["text"]["ne"]["headline"] and body["severity"] == "Severe"

    closure = await world.client.post(
        f"/api/v1/incidents/{incident}/closure-draft", headers=operator
    )
    assert closure.status_code == 200, closure.text
    road_update = closure.json()["road_update"]
    assert road_update["kind"] == "CLOSED" and road_update["cause"] == "FALLEN_TREE"
    async with world.factory() as db:
        assert (await db.scalar(select(AreaAlert).where(AreaAlert.status != "DRAFT"))) is None
    posted = await world.client.post(
        "/api/v1/official/road-updates", json=road_update, headers=operator
    )
    assert posted.status_code in (200, 201), posted.text  # the draft is a valid body
