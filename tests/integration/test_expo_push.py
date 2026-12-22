# ruff: noqa: F811  (the `world` fixture is imported from the road-update tests)
"""Expo push: devices registered per person, sent through a fake Expo endpoint,
invalid ones removed, and tokens never shown whole or written to the log."""

from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from app.alerts import engine, live
from app.alerts.live import AlertHub
from app.alerts.models import PushDevice
from app.alerts.push import ExpoPush, NoPush, PushMessage, push_delivery
from app.infrastructure.config import settings
from app.routing.osm_network import stretch_id
from tests.integration.test_alerts import HOME, _alerts, _assessment, _subscribe, _user_id
from tests.integration.test_phase_d_gate import _citizen
from tests.integration.test_road_updates_api import World, world  # noqa: F401

pytestmark = pytest.mark.asyncio

BC = stretch_id([2, 3])
PHONE = "ExponentPushToken[aaaaaaaaaaaaaaaaaaaaaa]"
TABLET = "ExpoPushToken[bbbbbbbbbbbbbbbbbbbbbbbb]"


@pytest.fixture(autouse=True)
def _setup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "trusted_proxy_hops", 1)
    monkeypatch.setattr(live, "_hub", AlertHub())


class FakeExpo:
    """Answers like Expo's push endpoint; a token in ``gone`` is no longer registered."""

    def __init__(self, gone: set[str] | None = None, status: int = 200) -> None:
        self.gone = gone or set()
        self.status = status
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.status != 200:
            return httpx.Response(self.status, json={"errors": [{"message": "down"}]})
        tickets = []
        for message in json.loads(request.content):
            if message["to"] in self.gone:
                tickets.append(
                    {
                        "status": "error",
                        "message": "not a registered push notification recipient",
                        "details": {"error": "DeviceNotRegistered"},
                    }
                )
            else:
                tickets.append({"status": "ok", "id": str(uuid.uuid4())})
        return httpx.Response(200, json={"data": tickets})

    def provider(self, world: World, **extra: Any) -> ExpoPush:
        client = httpx.AsyncClient(transport=httpx.MockTransport(self.handler))
        return ExpoPush(world.factory, client=client, url="https://expo.test/push", **extra)


async def _register(world: World, who: dict[str, str], token: str, **extra: Any) -> httpx.Response:
    body = {"token": token, "platform": "android", **extra}
    return await world.client.post("/api/v1/alerts/devices", json=body, headers=who)


def _message(user_id: uuid.UUID) -> PushMessage:
    return PushMessage(
        str(user_id), str(uuid.uuid4()), "Road closed", "सडक बन्द", "Body", "विवरण", {"kind": "X"}
    )


async def test_devices_are_registered_per_person_and_never_shown_whole(world: World) -> None:
    alice = await _citizen(world, age_days=30)
    bad = await _register(world, alice, "not-a-token-at-all-really")
    assert bad.status_code == 422
    made = await _register(world, alice, PHONE, language="ne")
    assert made.status_code == 201, made.text
    assert made.json()["token_hint"] == "…aaaa" and PHONE not in made.text
    again = await _register(world, alice, PHONE)  # the same phone again: updated, not doubled
    assert again.status_code == 201 and again.json()["id"] == made.json()["id"]

    listed = await world.client.get("/api/v1/alerts/devices", headers=alice)
    assert listed.json()["push_provider"] == "none"
    assert len(listed.json()["devices"]) == 1 and PHONE not in listed.text

    # The phone signs in to another account: it moves there.
    bob = await _citizen(world, age_days=30)
    await _register(world, bob, PHONE)
    assert (await world.client.get("/api/v1/alerts/devices", headers=alice)).json()["devices"] == []
    # Only the owner can remove it.
    gone = await world.client.post(
        "/api/v1/alerts/devices/remove", json={"token": PHONE}, headers=alice
    )
    assert gone.status_code == 204
    assert (
        len((await world.client.get("/api/v1/alerts/devices", headers=bob)).json()["devices"]) == 1
    )
    gone = await world.client.post(
        "/api/v1/alerts/devices/remove", json={"token": PHONE}, headers=bob
    )
    assert (await world.client.get("/api/v1/alerts/devices", headers=bob)).json()["devices"] == []
    assert (await world.client.get("/api/v1/alerts/devices")).status_code == 401


async def test_expo_gets_one_message_per_device_and_unregistered_ones_are_removed(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    who = await _citizen(world, age_days=30)
    await _register(world, who, PHONE, language="ne")
    await _register(world, who, TABLET, platform="ios")
    user = await _user_id(world, who)
    expo = FakeExpo(gone={TABLET})

    status = await expo.provider(world, access_token="secret-access").send(_message(user))
    assert status == "SENT"
    [request] = expo.requests
    assert request.headers["Authorization"] == "Bearer secret-access"
    sent = {m["to"]: m for m in json.loads(request.content)}
    assert sent[PHONE]["title"] == "सडक बन्द" and sent[TABLET]["title"] == "Road closed"
    assert sent[PHONE]["data"]["kind"] == "X" and sent[PHONE]["data"]["alert_id"]

    async with world.factory() as db:
        left = (await db.execute(select(PushDevice.token).where(PushDevice.user_id == user))).all()
    assert [t for (t,) in left] == [PHONE]  # Expo said the tablet is gone
    assert all(PHONE not in r.getMessage() and TABLET not in r.getMessage() for r in caplog.records)


async def test_expo_down_fails_softly_and_keeps_devices(world: World) -> None:
    who = await _citizen(world, age_days=30)
    user = await _user_id(world, who)
    expo = FakeExpo(status=503)
    assert await expo.provider(world).send(_message(user)) == "NO_DEVICE"
    await _register(world, who, PHONE)
    assert await expo.provider(world).send(_message(user)) == "FAILED"
    async with world.factory() as db:
        assert await db.scalar(select(PushDevice.token).where(PushDevice.user_id == user)) == PHONE


async def test_an_alert_goes_to_the_phone_through_expo(world: World) -> None:
    follower = await _citizen(world, age_days=30)
    await _subscribe(world, follower, HOME)
    await _register(world, follower, PHONE)
    now = datetime.now(UTC)
    await _assessment(world, BC, "OPEN", now - timedelta(minutes=9))
    await _assessment(world, BC, "LIKELY_BLOCKED", now - timedelta(minutes=8))
    expo = FakeExpo()
    outcome = await engine.run(world.factory, now=now, push=expo.provider(world))
    assert outcome.delivered == 1
    [alert] = (await _alerts(world, follower))["alerts"]
    assert alert["push_status"] == "SENT"
    [message] = json.loads(expo.requests[0].content)
    assert message["to"] == PHONE and message["data"]["alert_id"] == alert["id"]


async def test_push_is_off_unless_civix_push_says_expo(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert isinstance(push_delivery(world.factory), NoPush)
    monkeypatch.setattr(settings, "civix_push", "expo")
    assert isinstance(push_delivery(world.factory), ExpoPush)
    with pytest.raises(ValueError):
        push_delivery()  # Expo needs the database to find devices
    monkeypatch.setattr(settings, "alerts_push_provider", "log")
    assert isinstance(push_delivery(world.factory), ExpoPush)  # CIVIX_PUSH wins
