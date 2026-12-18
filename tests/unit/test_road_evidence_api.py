"""Road evidence through the API on a small live map, with in-memory storage.

Includes the earlier anonymous-closure case, now judged by the trust rules.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.main import app
from app.domain.enums import UserRole
from app.evidence.service import MemoryEvidenceRepository, RoadEvidenceService
from app.infrastructure.config import settings
from app.routing import service as routing_service
from app.routing.osm_network import stretch_id
from app.routing.service import RoutingService, reset_routing_service
from app.security.auth import get_optional_principal, get_principal
from app.security.rbac import Principal

pytestmark = pytest.mark.timeout(60)

TRIP = {
    "origin": {"lat": 27.7, "lon": 85.3005},
    "destination": {"lat": 27.7, "lon": 85.3055},
    "vehicle": "CAR",
    "mode": "FASTEST",
}
MIDDLE = stretch_id([2, 3])


@pytest.fixture
def live(monkeypatch: pytest.MonkeyPatch) -> Iterator[RoutingService]:
    from app.routing.engine import NetworkRoutingEngine
    from app.routing.importer import network_from_extract
    from app.routing.osm_network import parse_osm_xml
    from tests.unit.test_road_network import MAIN_NODES, MAIN_WAYS, _osm

    network = network_from_extract(parse_osm_xml(_osm(MAIN_NODES, MAIN_WAYS)))
    evidence = RoadEvidenceService(MemoryEvidenceRepository(), cache_seconds=0)
    service = RoutingService(NetworkRoutingEngine(network), road_evidence=evidence)
    monkeypatch.setattr(settings, "routing_demo_mode", False)
    monkeypatch.setattr(routing_service, "_service", service)
    yield service
    app.dependency_overrides.clear()
    reset_routing_service()


def _stretches(body: dict) -> set[str]:  # type: ignore[type-arg]
    return {segment["physical_segment_id"] for segment in body["road_segments"]}


def _sign_in_as(principal: Principal | None) -> None:
    app.dependency_overrides[get_optional_principal] = lambda: principal
    if principal is not None:
        app.dependency_overrides[get_principal] = lambda: principal


async def test_anonymous_reports_claiming_to_be_official_never_close_a_road(
    live: RoutingService,
) -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        before = (await client.post("/api/v1/routes/plan", json=TRIP)).json()
        assert MIDDLE in _stretches(before)
        forged = await client.post(
            "/api/v1/routing/evidence",
            json={
                "road_segment_id": MIDDLE,
                "condition": "IMPASSABLE",
                "source_type": "MUNICIPALITY_REPORT",
                "confidence": 1.0,
            },
        )
        assert forged.status_code == 422  # the client can't name a source or confidence
        forged_new = await client.post(
            "/api/v1/road-evidence/reports",
            json={"stretch_id": MIDDLE, "condition": "IMPASSABLE", "trust": "OFFICIAL"},
        )
        assert forged_new.status_code == 422
        for _ in range(10):  # many anonymous reports still count as one source
            legacy = await client.post(
                "/api/v1/routing/evidence",
                json={"road_segment_id": MIDDLE, "condition": "IMPASSABLE"},
            )
            assert legacy.status_code == 201
            assert legacy.json()["verification_status"] == "PENDING"
            assert legacy.json()["provenance"]["trust"] == "ANONYMOUS"
            new = await client.post(
                "/api/v1/road-evidence/reports",
                json={"stretch_id": MIDDLE, "condition": "IMPASSABLE"},
            )
            assert new.status_code == 201
            assert new.json()["evidence"]["trust"] == "ANONYMOUS"
        status = (await client.get(f"/api/v1/road-evidence/status/{MIDDLE}")).json()
        assert status["status"] == "CAUTION"
        reasons = {reason["code"] for reason in status["reasons"]}
        assert {"ANONYMOUS_COUNTED_ONCE", "MAP_ONLY"} <= reasons  # shown, not routed around
        assert "evidence_ids" not in status  # who sent what stays private
        after = (await client.post("/api/v1/routes/plan", json=TRIP)).json()
        assert MIDDLE in _stretches(after)
        reroute = await client.post("/api/v1/routes/reroute", json={"route_id": before["id"]})
        assert reroute.json()["affected"] is False
    assert live.road_evidence is not None
    stored = live.road_evidence.repository.evidence  # type: ignore[attr-defined]
    assert {item.trust.value for item in stored} == {"ANONYMOUS"}


async def test_two_signed_in_people_reroute_traffic(live: RoutingService) -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        before = (await client.post("/api/v1/routes/plan", json=TRIP)).json()
        for _ in range(2):
            _sign_in_as(Principal(uuid.uuid4(), UserRole.CITIZEN, None))
            sent = await client.post(
                "/api/v1/road-evidence/reports",
                json={"stretch_id": MIDDLE, "condition": "IMPASSABLE"},
            )
            assert sent.status_code == 201
            assert sent.json()["evidence"]["trust"] == "SIGNED_IN"
        assert sent.json()["assessment"]["status"] == "IMPASSABLE"
        listed = (await client.get("/api/v1/road-evidence/status")).json()
        assert [item["stretch_id"] for item in listed] == [MIDDLE]
        after = (await client.post("/api/v1/routes/plan", json=TRIP)).json()
        assert MIDDLE not in _stretches(after)
        reroute = (
            await client.post("/api/v1/routes/reroute", json={"route_id": before["id"]})
        ).json()
        assert reroute["affected"] is True

        # The history is for officials only.
        citizen_history = await client.get(f"/api/v1/official/road-evidence/{MIDDLE}/history")
        assert citizen_history.status_code == 403
        _sign_in_as(Principal(uuid.uuid4(), UserRole.MUNICIPAL_VIEWER, uuid.uuid4()))
        history = (await client.get(f"/api/v1/official/road-evidence/{MIDDLE}/history")).json()
        assert history["assessments"][0]["status"] == "IMPASSABLE"
        assert len(history["assessments"][0]["evidence_ids"]) == 2


async def test_unknown_stretch_and_no_photo_endpoint(live: RoutingService) -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        unknown = await client.post(
            "/api/v1/road-evidence/reports", json={"stretch_id": "nope", "condition": "IMPASSABLE"}
        )
        assert unknown.status_code == 422
        photo = await client.post("/api/v1/road-evidence/photos", json={})
        assert photo.status_code in {404, 405}


async def test_replay_plays_a_past_flood_without_touching_live_state(live: RoutingService) -> None:
    start = datetime(2025, 9, 27, 6, 0, tzinfo=UTC)
    other = stretch_id([3, 4])

    def at(minutes: float) -> str:
        return (start + timedelta(minutes=minutes)).isoformat()

    body = {
        "title": "Test flood",
        "include_geometry": True,
        "risk_rows": [
            {"road_stretch_id": other, "risk": 0.9, "confidence": 0.9, "assessed": at(-600)}
        ],
        "events": [
            {"at": at(0), "type": "RAINFALL", "mm_per_hour": 30},
            {
                "at": at(10),
                "type": "REPORT",
                "stretch_ids": [MIDDLE],
                "condition": "IMPASSABLE",
                "reporter": "SIGNED_IN",
                "source": "ram",
            },
            {
                "at": at(20),
                "type": "REPORT",
                "stretch_ids": [MIDDLE],
                "condition": "IMPASSABLE",
                "reporter": "SIGNED_IN",
                "source": "sita",
            },
            {
                "at": at(25),
                "type": "PHOTO",
                "stretch_ids": [other],
                "condition": "IMPASSABLE",
                "confidence": 1.0,
                "source": "hari",
            },
            {"at": at(30), "type": "CLOSURE", "stretch_ids": [other], "until": at(90)},
            {"at": at(60), "type": "CLOSURE_END", "stretch_ids": [other]},
            {"at": at(60), "type": "RAINFALL", "mm_per_hour": 0},
        ],
    }
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        reply = await client.post("/api/v1/replay", json=body)
        assert reply.status_code == 200, reply.text
        result = reply.json()
        assert result["mode"] == "REPLAY"
        assert "Nothing here is live" in result["notice"]
        timeline = {
            datetime.fromisoformat(frame["at"]).isoformat(): {
                c["stretch_id"]: c["status"] for c in frame["changes"]
            }
            for frame in result["frames"]
        }
        assert timeline[at(0)][other] == "CAUTION"  # rain made the risk row count
        assert timeline[at(10)][MIDDLE] == "CAUTION"  # one person
        assert timeline[at(20)][MIDDLE] == "IMPASSABLE"  # a second, independent person
        assert other not in timeline.get(at(25), {})  # one photo doesn't close it
        assert timeline[at(30)][other] == "CLOSED"  # the official closure wins
        assert timeline[at(60)][other] != "CLOSED"
        changed = result["frames"][0]["changes"][0]
        assert changed["geometry"]["type"] == "LineString" and changed["road_name"]

        # Nothing reached live state.
        assert (await client.get("/api/v1/road-evidence/status")).json() == []

        too_many = await client.post(
            "/api/v1/replay",
            json={"events": body["events"], "step_minutes": 0.001, "until": at(60 * 24 * 30)},
        )
        assert too_many.status_code == 422
