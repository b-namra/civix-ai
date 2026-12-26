# ruff: noqa: F811  (the `world` fixture is imported from the road-update tests)
"""Phase D gate: citizens' GPS reports reach the road, the road status, and the route.

* Two settled citizens report the same stretch through ``POST /observations``: it
  becomes likely_blocked, and a planned trip across it goes around it.
* Where that stretch is the only way, the trip still goes through it, slower.
* Five new accounts on one device change nothing.
* A report far from any road is stored unlinked, and says so.
* Live rain from the rain-ingest job scales the risk table in routing; when the
  feed fails, the risk table has no effect.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text

from app.domain.enums import UserRole
from app.domain.models import Observation
from app.infrastructure.config import settings
from app.rain.ingest import ingest
from app.roadevidence.rain import SqlRainSource
from app.roadevidence.risk_table import SqlRiskSource, store_readings
from app.roadevidence.rules import RiskReading
from app.routing.osm_network import stretch_id
from app.routing.service import stretch_locator
from app.security.auth import optional_principal
from app.security.rbac import Principal
from tests.integration.test_road_updates_api import World, world  # noqa: F401
from tests.unit.test_road_network import LAT, MAIN_NODES, MAIN_WAYS
from tests.unit.test_routing_api import TRIP, _live_service, _stretches

pytestmark = pytest.mark.asyncio

BC = stretch_id([2, 3])
NEAR_BC = {"latitude": LAT + 0.0001, "longitude": 85.303}
FAR = {"latitude": LAT + 0.01, "longitude": 85.303}


@pytest.fixture(autouse=True)
def _proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "trusted_proxy_hops", 1)


async def _citizen(world: World, *, age_days: float) -> dict[str, str]:
    """A signed-in citizen whose account is ``age_days`` old."""
    username = await world.official(UserRole.CITIZEN)
    async with world.factory() as db:
        await db.execute(
            text("UPDATE users SET created_at = :at WHERE external_subject = :subject"),
            {"at": datetime.now(UTC) - timedelta(days=age_days), "subject": f"test:{username}"},
        )
        await db.commit()
    response = await world.login(username)
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


async def _observe(
    world: World,
    headers: dict[str, str],
    *,
    address: str,
    where: dict[str, float] = NEAR_BC,
    category: str = "FALLEN_TREE",
    device: str | None = None,
) -> dict[str, Any]:
    extra = {"X-Forwarded-For": address} | ({"X-Device-Id": device} if device else {})
    response = await world.client.post(
        "/api/v1/observations",
        json={
            **where,
            "observed_at": datetime.now(UTC).isoformat(),
            "category_suggested": category,
        },
        headers=headers | extra,
    )
    assert response.status_code == 202, response.text
    return response.json()  # type: ignore[no-any-return]


async def _plan(world: World) -> dict[str, Any]:
    response = await world.client.post("/api/v1/routes/plan", json=TRIP)
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


async def test_two_settled_citizens_make_a_road_likely_blocked_and_the_trip_goes_around(
    world: World,
) -> None:
    before = await _plan(world)
    assert BC in _stretches(before)

    asha = await _citizen(world, age_days=60)
    binod = await _citizen(world, age_days=60)
    first = await _observe(world, asha, address="198.51.100.1")
    assert (first["road_stretch_id"], first["road_status"]) == (BC, "caution")
    assert first["road_link"]["reason"] == "LINKED"
    assert first["road_report"] == {"submitted": True, "condition": "IMPASSABLE", "reason": None}
    second = await _observe(world, binod, address="198.51.100.2")
    assert second["road_status"] == "likely_blocked"

    after = await _plan(world)
    assert BC not in _stretches(after)  # it goes around: the road is 4x slower, not closed
    assert after["duration_seconds"] >= before["duration_seconds"]
    [effect] = world.service.evidence_board.effects()
    assert effect.stretch_id == BC and not effect.blocked

    # The link is stored with the observation, and "my reports" shows the status now.
    async with world.factory() as db:
        stored = (
            (await db.execute(select(Observation).where(Observation.road_stretch_id == BC)))
            .scalars()
            .all()
        )
    assert len(stored) == 2 and all(o.road_snap_m and o.road_snap_m < 40 for o in stored)
    mine = (await world.client.get("/api/v1/observations/mine", headers=asha)).json()
    assert [(r["road_stretch_id"], r["road_status"]["status"]) for r in mine] == [
        (BC, "LIKELY_BLOCKED")
    ]
    assert mine[0]["road_status"]["label"] == "likely_blocked"
    assert "INDEPENDENT_CITIZENS" in mine[0]["road_status"]["reasons"]
    assert mine[0]["road_condition"] == "IMPASSABLE"


async def test_five_new_accounts_on_one_device_change_nothing(world: World) -> None:
    before = await _plan(world)
    for _ in range(5):
        fresh = await _citizen(world, age_days=0.1)
        body = await _observe(world, fresh, address="203.0.113.5", device="one-phone")
        assert body["road_report"]["submitted"] is True  # stored and passed on...
    assert body["road_status"] == "ok"  # ...but counted as one weak voice
    after = await _plan(world)
    assert BC in _stretches(after)
    assert after["duration_seconds"] == pytest.approx(before["duration_seconds"])
    assert world.service.evidence_board.effects() == []


async def test_far_reports_are_kept_unlinked_and_some_categories_say_nothing(
    world: World,
) -> None:
    citizen = await _citizen(world, age_days=60)
    far = await _observe(world, citizen, address="198.51.100.9", where=FAR)
    assert far["road_stretch_id"] is None and far["road_status"] is None
    assert far["road_link"]["reason"] == "NO_ROAD_WITHIN_RANGE"
    assert "not linked" in far["road_link"]["message"]
    assert far["road_report"]["reason"] == "NO_ROAD_WITHIN_RANGE"
    dumping = await _observe(world, citizen, address="198.51.100.9", category="ILLEGAL_DUMPING")
    assert dumping["road_stretch_id"] == BC and dumping["road_status"] == "ok"
    assert dumping["road_report"] == {
        "submitted": False,
        "condition": None,
        "reason": "SAYS_NOTHING_ABOUT_THE_ROAD",
    }
    ids = [uuid.UUID(far["observation_id"]), uuid.UUID(dumping["observation_id"])]
    async with world.factory() as db:
        rows = (
            await db.execute(
                select(Observation.id, Observation.road_stretch_id).where(Observation.id.in_(ids))
            )
        ).all()
    assert dict(rows) == {ids[0]: None, ids[1]: BC}
    mine = (await world.client.get("/api/v1/observations/mine", headers=citizen)).json()
    assert {
        (r["road_stretch_id"], r["road_status"] and r["road_status"]["label"]) for r in mine
    } == {(None, None), (BC, "ok")}
    # Observations need a sign-in; an anonymous road report is stored but not counted.
    assert (
        await world.client.post(
            "/api/v1/observations",
            json={**NEAR_BC, "observed_at": datetime.now(UTC).isoformat()},
        )
    ).status_code == 401
    anonymous = await world.client.post(
        "/api/v1/routing/evidence",
        json={**NEAR_BC, "condition": "IMPASSABLE"},
        headers={"X-Forwarded-For": "203.0.113.9"},
    )
    assert anonymous.status_code == 201 and anonymous.json()["provenance"]["counted"] is False


async def test_the_only_way_through_stays_routable_just_slower(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.api.main import app

    service = _live_service(monkeypatch, MAIN_NODES, [MAIN_WAYS[0]])  # Main Road only
    whole = stretch_id([1, 2, 3, 4])
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            before = (await c.post("/api/v1/routes/plan", json=TRIP)).json()
            for n in range(2):
                user = Principal(
                    user_id=uuid.uuid4(),
                    role=UserRole.CITIZEN,
                    municipality_id=None,
                    account_created_at=datetime(2025, 1, 1, tzinfo=UTC),
                )
                app.dependency_overrides[optional_principal] = lambda u=user: u
                report = await c.post(
                    "/api/v1/routing/evidence",
                    json={**NEAR_BC, "condition": "IMPASSABLE"},
                    headers={"X-Forwarded-For": f"198.51.100.{n + 20}"},
                )
                assert report.status_code == 201, report.text
            assert report.json()["road_status"] == "likely_blocked"
            after = await c.post("/api/v1/routes/plan", json=TRIP)
    finally:
        app.dependency_overrides.pop(optional_principal, None)
    assert after.status_code == 200, after.text
    assert whole in _stretches(after.json())
    assert after.json()["duration_seconds"] > before["duration_seconds"]
    assert all(not e.blocked for e in service.evidence_board.effects())


def _rain_client(mm_per_hour: float | None, status: int = 200) -> httpx.AsyncClient:
    from app.rain.grid import cells

    grid = cells()
    end = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    times = [(end - timedelta(hours=23 - i)).strftime("%Y-%m-%dT%H:%M") for i in range(24)]

    def handler(request: httpx.Request) -> httpx.Response:
        if mm_per_hour is None:
            return httpx.Response(status, text="down")
        place = {"hourly": {"time": times, "precipitation": [mm_per_hour] * 24}}
        return httpx.Response(200, json=[place] * len(grid))

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_live_rain_scales_the_risk_table_in_routing_and_a_failed_feed_turns_it_off(
    world: World,
) -> None:
    board = world.service.evidence_board
    board.risk = SqlRiskSource(world.factory)
    rain = SqlRainSource(world.factory, stretch_locator(world.service), refresh_seconds=0)
    board.rain = rain
    async with world.factory() as db:
        await store_readings(db, [RiskReading(BC, 0.95, 0.9, True, datetime.now(UTC))])
    before = await _plan(world)

    # No fetch yet: the feed is unavailable, so the risk table does nothing.
    assert (await board.assess(BC)).reasons[0].code == "RAIN_FEED_DOWN"

    async with _rain_client(12.0) as client:  # 36 mm in 3 h: the full effect
        assert await ingest(world.factory, client) is True
    status = (await world.client.get("/api/v1/routing/rain")).json()
    assert status["available"] is True and status["wet_cells"] == status["cells"] == 24
    wet = await board.assess(BC)
    assert (wet.status.value, wet.reasons[0].code) == ("CAUTION", "RISK_TABLE")
    await board.refresh()
    [effect] = board.effects()  # risk only, no reports: found through the risk candidates
    assert effect.stretch_id == BC and effect.time_factor == 1.3 and not effect.blocked
    slower = await _plan(world)
    assert slower["duration_seconds"] >= before["duration_seconds"]

    # The next fetch fails: the flag goes down and the risk table stops counting.
    async with _rain_client(None) as client:
        assert await ingest(world.factory, client) is False
    assert (await world.client.get("/api/v1/routing/rain")).json()["available"] is False
    assert (await board.assess(BC)).reasons[0].code == "RAIN_FEED_DOWN"
    await board.refresh()
    assert board.effects() == []

    # A good fetch that is too old counts as no feed too.
    async with _rain_client(12.0) as client:
        await ingest(world.factory, client, now=datetime.now(UTC) - timedelta(hours=3))
    assert (await board.assess(BC)).reasons[0].code == "RAIN_FEED_DOWN"

    # Dry valley: the feed works and the risk table has no effect.
    async with _rain_client(0.0) as client:
        await ingest(world.factory, client)
    assert (await board.assess(BC)).reasons[0].code == "RISK_NO_RAIN"
