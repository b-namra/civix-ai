# ruff: noqa: F811  (the `world` fixture is imported from the road-update tests)
"""Alerts end to end: subscriptions, road changes, rain, quiet period, hourly limit,
the live streams, phone push (log only) and the CAP feed of official alerts."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from lxml import etree
from sqlalchemy import select

from app.alerts import engine, live
from app.alerts.live import AlertHub
from app.alerts.models import UserAlert
from app.alerts.push import LogPush
from app.domain.core_models import Alert, User
from app.domain.enums import ApprovalState, IncidentCategory, UserRole
from app.domain.models import Incident
from app.rain.grid import cell_id_for
from app.roadevidence.models import RainCellTotal, RainFeedStatus, RoadAssessmentRow
from app.roadevidence.rules import Params
from app.roadevidence.store import RoadEvidenceBoard, SqlRepository
from app.routing.osm_network import stretch_id
from tests.integration.test_phase_d_gate import _citizen, _observe, _plan
from tests.integration.test_road_updates_api import World, _closure, world  # noqa: F401
from tests.unit.test_road_network import LAT

pytestmark = pytest.mark.asyncio

AB, BC, CD = stretch_id([1, 2]), stretch_id([2, 3]), stretch_id([3, 4])
HOME = {"kind": "AREA", "name": "Home", "latitude": LAT, "longitude": 85.303, "radius_m": 400}
SCHEMA = etree.XMLSchema(etree.parse(str(Path(__file__).parents[1] / "fixtures/cap/CAP-v1.2.xsd")))
CAP = "{urn:oasis:names:tc:emergency:cap:1.2}"


@pytest.fixture(autouse=True)
def _setup(monkeypatch: pytest.MonkeyPatch) -> AlertHub:
    from app.infrastructure.config import settings

    monkeypatch.setattr(settings, "trusted_proxy_hops", 1)
    hub = AlertHub()  # in-process: the test's streams get what the job publishes
    monkeypatch.setattr(live, "_hub", hub)
    return hub


async def _subscribe(world: World, who: dict[str, str], body: dict[str, Any]) -> dict[str, Any]:
    response = await world.client.post("/api/v1/alerts/subscriptions", json=body, headers=who)
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


async def _assessment(world: World, stretch: str, status: str, at: datetime) -> None:
    async with world.factory() as db:
        db.add(
            RoadAssessmentRow(
                id=uuid.uuid4(),
                road_stretch_id=stretch,
                status=status,
                confidence=0.6,
                reasons=[],
                inputs={},
                computed_at=at,
            )
        )
        await db.commit()


async def _alerts(world: World, who: dict[str, str]) -> dict[str, Any]:
    response = await world.client.get("/api/v1/alerts", headers=who)
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


async def test_two_citizens_block_a_road_and_the_area_gets_one_bilingual_alert(
    world: World, _setup: AlertHub
) -> None:
    # Reports go to a database-backed board, so the alert job can read the verdicts.
    board = RoadEvidenceBoard(SqlRepository(world.factory))
    world.service.evidence_board = board
    follower = await _citizen(world, age_days=30)
    sub = await _subscribe(world, follower, HOME)
    assert sub["stretches"] >= 3 and sub["rain_cells"] >= 1
    stream = _setup.subscribe(user_id=str(await _user_id(world, follower)))

    for n, citizen in enumerate([await _citizen(world, age_days=60) for _ in range(2)]):
        await _observe(world, citizen, address=f"198.51.100.{n + 1}")
    push = LogPush()
    outcome = await engine.run(world.factory, push=push, publish=_setup.publish)
    assert (outcome.created, outcome.delivered) == (1, 1)

    body = await _alerts(world, follower)
    [alert] = body["alerts"]
    assert body["unread"] == 1
    assert (alert["status"], alert["source"], alert["stretch_id"]) == (
        "LIKELY_BLOCKED",
        "CITIZEN_REPORTS",
        BC,
    )
    assert alert["title"]["en"] == "Road likely blocked: Home"
    assert "नागरिकको रिपोर्ट" in alert["body"]["ne"]
    assert alert["push_status"] == "LOGGED" and push.sent[0].alert_id == alert["id"]
    assert stream.get_nowait()["alert"]["id"] == alert["id"]  # the open app got it at once

    # The reporters themselves follow nothing, so they get nothing. A second run is quiet.
    again = await engine.run(world.factory, push=push)
    assert again.created == 0

    read = await world.client.post(f"/api/v1/alerts/{alert['id']}/read", headers=follower)
    assert read.status_code == 200 and read.json()["read_at"]
    assert (await _alerts(world, follower))["unread"] == 0


async def _user_id(world: World, who: dict[str, str]) -> uuid.UUID:
    me = await world.client.get("/api/v1/auth/me", headers=who)
    if me.status_code == 200 and "user_id" in me.json():
        return uuid.UUID(me.json()["user_id"])
    token = who["Authorization"].removeprefix("Bearer ")
    from app.security.sessions import resolve_token

    async with world.factory() as db:
        identity = await resolve_token(db, token)
    assert identity is not None
    return identity.principal.user_id


async def test_a_flapping_road_alerts_once_within_the_quiet_period(world: World) -> None:
    follower = await _citizen(world, age_days=30)
    await _subscribe(world, follower, HOME)
    now = datetime.now(UTC)
    await _assessment(world, BC, "OPEN", now - timedelta(minutes=9))
    await _assessment(world, BC, "LIKELY_BLOCKED", now - timedelta(minutes=8))
    assert (await engine.run(world.factory, now=now)).created == 1
    await _assessment(world, BC, "OPEN", now + timedelta(minutes=5))
    await _assessment(world, BC, "LIKELY_BLOCKED", now + timedelta(minutes=10))
    later = await engine.run(world.factory, now=now + timedelta(minutes=11))
    assert (later.created, later.repeats) == (0, 1)
    # After the quiet period the same change is news again.
    await _assessment(world, BC, "OPEN", now + timedelta(hours=3))
    await _assessment(world, BC, "LIKELY_BLOCKED", now + timedelta(hours=3, minutes=1))
    assert (await engine.run(world.factory, now=now + timedelta(hours=3, minutes=2))).created == 1
    # A confidence change alone (LIKELY_BLOCKED again) is not a change.
    await _assessment(world, BC, "LIKELY_BLOCKED", now + timedelta(hours=6))
    quiet = await engine.run(world.factory, now=now + timedelta(hours=6, minutes=1))
    assert quiet.created == 0


async def test_an_official_closure_reaches_a_trip_live_and_once_per_person(
    world: World, _setup: AlertHub
) -> None:
    follower = await _citizen(world, age_days=30)
    trip = await _plan(world)
    sub = await _subscribe(
        world, follower, {"kind": "TRIP", "name": "Office", "trip_id": trip["id"]}
    )
    await _subscribe(world, follower, HOME)  # the area covers the same road
    assert sub["expires_at"]  # a trip stops by itself
    trip_stream = _setup.subscribe(trip_id=trip["id"])

    officer = await world.token(UserRole.MUNICIPAL_OPERATOR)
    created = await world.client.post(
        "/api/v1/official/road-updates", json=_closure(BC), headers=officer
    )
    assert created.status_code == 201, created.text
    outcome = await engine.run(world.factory, publish=_setup.publish)
    assert outcome.created == 1  # two subscriptions, one person, one alert

    [alert] = (await _alerts(world, follower))["alerts"]
    assert (alert["status"], alert["source"]) == ("CLOSED", "OFFICIAL")
    assert alert["title"]["en"].startswith("Road closed: ")
    assert "अधिकारीहरूले" in alert["body"]["ne"]
    assert alert["push_status"] == "DISABLED"  # no provider: push is off by default
    assert trip_stream.get_nowait()["alert"]["id"] == alert["id"]


async def test_the_hourly_limit_lists_the_rest_without_sending_them(world: World) -> None:
    follower = await _citizen(world, age_days=30)
    await _subscribe(world, follower, HOME)
    now = datetime.now(UTC)
    for stretch in (AB, BC, CD):
        await _assessment(world, stretch, "LIKELY_BLOCKED", now - timedelta(minutes=1))
    push = LogPush()
    outcome = await engine.run(
        world.factory, now=now, params=Params(alert_user_hourly_limit=2), push=push
    )
    assert (outcome.created, outcome.delivered, outcome.rate_limited) == (3, 2, 1)
    alerts = (await _alerts(world, follower))["alerts"]
    assert sorted(a["delivery"] for a in alerts) == ["DELIVERED", "DELIVERED", "RATE_LIMITED"]
    assert len(push.sent) == 2


async def test_rain_past_the_heuristic_threshold_alerts_once_and_not_without_data(
    world: World,
) -> None:
    follower = await _citizen(world, age_days=30)
    await _subscribe(world, follower, HOME)
    cell = cell_id_for(LAT, 85.303)
    assert cell is not None
    now = datetime.now(UTC)

    async def rain(mm_short: float, *, ok: bool = True) -> None:
        async with world.factory() as db:
            await db.merge(
                RainFeedStatus(
                    id=1, ok=ok, checked_at=now, last_success_at=now, source="test", error=None
                )
            )
            await db.merge(
                RainCellTotal(
                    cell_id=cell,
                    latitude=LAT,
                    longitude=85.303,
                    mm_short=mm_short,
                    mm_long=mm_short,
                    window_end=now,
                    fetched_at=now,
                    source="test",
                )
            )
            await db.commit()

    await rain(35.0, ok=False)
    assert (await engine.run(world.factory, now=now)).rain == 0  # feed down: no rain alerts
    await rain(35.0)
    first = await engine.run(world.factory, now=now)
    assert first.rain == 1  # the short window crossed; the long one waits
    [alert] = (await _alerts(world, follower))["alerts"]
    assert alert["source"] == "RAIN_HEURISTIC" and "not a flood forecast" in alert["body"]["en"]
    assert "३५ मिमि" in alert["body"]["ne"]
    assert (await engine.run(world.factory, now=now)).rain == 0  # still raining: no repeat
    await rain(60.0)
    second = await engine.run(world.factory, now=now)
    assert second.rain == 1  # now past 50 mm in 24 h as well


async def test_cap_feed_has_official_alerts_only_and_validates(world: World) -> None:
    officer = await world.token(UserRole.MUNICIPAL_OPERATOR)
    created = await world.client.post(
        "/api/v1/official/road-updates", json=_closure(BC), headers=officer
    )
    assert created.status_code == 201
    await _assessment(world, CD, "LIKELY_BLOCKED", datetime.now(UTC))  # citizens only

    async with world.factory() as db:
        municipality = await world.municipality("A")
        incident = Incident(
            id=uuid.uuid4(),
            municipality_id=municipality,
            canonical_category=next(iter(IncidentCategory)),
        )
        db.add(incident)
        await db.flush()
        db.add(
            Alert(
                id=uuid.uuid4(),
                incident_id=incident.id,
                draft_text="Water main burst near the bridge. Avoid the area.",
                generated_by="test",
                approval_state=ApprovalState.PUBLISHED,
                published_at=datetime.now(UTC),
                severity=0.6,
                channels=["app"],
            )
        )
        db.add(
            Alert(
                id=uuid.uuid4(),
                incident_id=incident.id,
                draft_text="A draft nobody approved",
                generated_by="test",
                approval_state=ApprovalState.PENDING,
                severity=0.9,
                channels=["app"],
            )
        )
        await db.commit()

    response = await world.client.get("/api/v1/alerts/cap.xml")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/atom+xml")
    feed = etree.fromstring(response.content)
    messages = list(feed.iter(f"{CAP}alert"))
    assert len(messages) == 2
    for message in messages:
        assert SCHEMA.validate(message), SCHEMA.error_log
    assert b"draft nobody approved" not in response.content
    assert b"Pipe work" not in response.content  # an official's note is not public
    assert CD.encode() not in response.content

    identifier = messages[0].findtext(f"{CAP}identifier")
    single = await world.client.get(f"/api/v1/alerts/cap/{identifier}.xml")
    assert single.status_code == 200 and single.headers["content-type"] == "application/cap+xml"
    assert SCHEMA.validate(etree.fromstring(single.content))
    assert (await world.client.get("/api/v1/alerts/cap/nope.xml")).status_code == 404


async def test_alerts_are_private_and_subscriptions_are_checked(world: World) -> None:
    assert (await world.client.get("/api/v1/alerts")).status_code == 401
    assert (await world.client.get("/api/v1/alerts/events")).status_code == 401
    asha = await _citizen(world, age_days=30)
    binod = await _citizen(world, age_days=30)
    await _subscribe(world, asha, HOME)
    await _assessment(world, BC, "LIKELY_BLOCKED", datetime.now(UTC))
    await engine.run(world.factory)
    [alert] = (await _alerts(world, asha))["alerts"]
    assert (await _alerts(world, binod))["alerts"] == []
    other = await world.client.post(f"/api/v1/alerts/{alert['id']}/read", headers=binod)
    assert other.status_code == 404

    too_big = HOME | {"radius_m": 50_000}
    response = await world.client.post("/api/v1/alerts/subscriptions", json=too_big, headers=asha)
    assert response.status_code == 422
    missing = {"kind": "TRIP", "name": "Gone", "trip_id": "no-such-trip"}
    response = await world.client.post("/api/v1/alerts/subscriptions", json=missing, headers=asha)
    assert response.status_code == 404

    subs = (await world.client.get("/api/v1/alerts/subscriptions", headers=asha)).json()
    gone = await world.client.delete(f"/api/v1/alerts/subscriptions/{subs[0]['id']}", headers=binod)
    assert gone.status_code == 404
    ok = await world.client.delete(f"/api/v1/alerts/subscriptions/{subs[0]['id']}", headers=asha)
    assert ok.status_code == 204
    assert (await world.client.get("/api/v1/alerts/subscriptions", headers=asha)).json() == []
    async with world.factory() as db:  # the alert stays listed
        assert (await db.execute(select(UserAlert))).scalars().first() is not None
    assert User  # imported for type checkers


class _OpenRequest:
    async def is_disconnected(self) -> bool:
        return False


async def test_the_existing_trip_stream_carries_alert_events(
    world: World, _setup: AlertHub
) -> None:
    import asyncio
    import json

    from app.api.routes.routing import trip_events

    trip = await _plan(world)
    response = await trip_events(trip["id"], _OpenRequest())  # type: ignore[arg-type]
    events = response.body_iterator
    assert (await anext(events)).startswith("retry:")  # type: ignore[call-overload]
    assert (await anext(events)).startswith("event: status")  # type: ignore[call-overload]
    waiting = asyncio.ensure_future(anext(events))  # type: ignore[call-overload]
    await asyncio.sleep(0.05)
    await _setup.publish(
        {"user_id": "x", "trip_id": trip["id"], "alert": {"id": "a1", "kind": "ROAD_STATUS"}}
    )
    chunk = await asyncio.wait_for(waiting, timeout=5)
    head, data = chunk.strip().split("\n")[0], chunk.strip().split("\n")[-1]
    assert head == "event: alert" and json.loads(data.removeprefix("data: "))["id"] == "a1"
    await events.aclose()  # type: ignore[attr-defined]
