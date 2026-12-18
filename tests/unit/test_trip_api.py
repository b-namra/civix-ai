"""The live trip endpoints on top of the trip store (memory here, Redis live)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.main import app
from app.api.routes.routing import trip_events
from app.infrastructure.config import settings
from app.routing import service as routing_service
from app.routing.engine import NetworkRoutingEngine
from app.routing.service import RoutingService, reset_routing_service
from tests.unit.test_road_network import MAIN_NODES, MAIN_WAYS, _main, _network
from tests.unit.test_time_aware_routing import FakeUpdates, _effect

pytestmark = pytest.mark.timeout(60)

TRIP = {
    "origin": {"lat": 27.7, "lon": 85.3005},
    "destination": {"lat": 27.7, "lon": 85.3055},
    "vehicle": "CAR",
    "mode": "FASTEST",
}


@pytest.fixture
def live(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[RoutingService, FakeUpdates]]:
    updates = FakeUpdates()
    service = RoutingService(NetworkRoutingEngine(_network(MAIN_NODES, MAIN_WAYS)), updates=updates)  # type: ignore[arg-type]
    monkeypatch.setattr(settings, "routing_demo_mode", False)
    monkeypatch.setattr(routing_service, "_service", service)
    yield service, updates
    reset_routing_service()


class _Connected:
    async def is_disconnected(self) -> bool:
        return False


def _event(chunk: str) -> dict:  # type: ignore[type-arg]
    data = next(line for line in chunk.splitlines() if line.startswith("data: "))
    return json.loads(data.removeprefix("data: "))  # type: ignore[no-any-return]


async def test_status_stream_keep_and_accept(live: tuple[RoutingService, FakeUpdates]) -> None:
    service, updates = live
    _, _, bc, _ = _main()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        route = (await client.post("/api/v1/routes/plan", json=TRIP)).json()
        status = (await client.get(f"/api/v1/routes/{route['id']}/live")).json()
        assert status["state"] == "OK" and status["revision"] == 0

        response = await trip_events(route["id"], _Connected())  # type: ignore[arg-type]
        stream = response.body_iterator
        assert (await anext(stream)).startswith("retry:")  # type: ignore[union-attr]
        assert _event(await anext(stream))["revision"] == 0  # type: ignore[arg-type]

        now = datetime.now(tz=UTC)
        updates.set(_effect(bc, now, now + timedelta(hours=1)))
        await service.live.check_all()
        warned = _event(await anext(stream))  # type: ignore[arg-type]
        assert warned["state"] == "BLOCKED_AHEAD" and warned["proposal"]["kind"] == "BLOCKED_AHEAD"
        await stream.aclose()  # type: ignore[union-attr]

        kept = await client.post(
            f"/api/v1/routes/{route['id']}/keep", json={"proposal_id": warned["proposal"]["id"]}
        )
        assert kept.status_code == 200 and kept.json()["proposal"] is None
        assert kept.json()["state"] == "BLOCKED_AHEAD"  # still shown as blocked
        stale = await client.post(
            f"/api/v1/routes/{route['id']}/accept", json={"proposal_id": warned["proposal"]["id"]}
        )
        assert stale.status_code == 409

        # An explicit reroute check reports the closure again; then accept it.
        rerouted = (
            await client.post("/api/v1/routes/reroute", json={"route_id": route["id"]})
        ).json()
        assert rerouted["affected"] is True
        fresh = (await client.get(f"/api/v1/routes/{route['id']}/live")).json()
        accepted = await client.post(
            f"/api/v1/routes/{route['id']}/accept", json={"proposal_id": fresh["proposal"]["id"]}
        )
        assert accepted.status_code == 200
        body = accepted.json()
        assert body["state"] == "OK"
        assert bc not in {s["physical_segment_id"] for s in body["route"]["road_segments"]}

        moved = await client.post(
            f"/api/v1/routes/{route['id']}/position", json={"lat": 27.7, "lon": 85.301}
        )
        assert moved.status_code == 200 and moved.json()["off_route_m"] is not None

        missing = await client.get("/api/v1/routes/not-a-trip/live")
        assert missing.status_code == 404
