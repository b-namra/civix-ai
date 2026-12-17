"""API-level routing tests: the demo fixture when enabled, and live mode without a map."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.main import app
from app.infrastructure.config import settings
from app.routing import service as routing_service
from app.routing.service import LiveNetworkProvider, RoutingService, reset_routing_service


@pytest.fixture(autouse=True)
def demo_mode(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """These flow tests use the demo fixture, so they switch demo mode on explicitly."""
    monkeypatch.setattr(settings, "routing_demo_mode", True)
    reset_routing_service()
    yield
    reset_routing_service()


def _live_service_without_map() -> RoutingService:
    async def latest() -> str | None:
        return None

    async def load() -> None:
        raise AssertionError("must not load when nothing is imported")

    return RoutingService(provider=LiveNetworkProvider(load, latest))


def test_demo_mode_is_off_by_default() -> None:
    assert type(settings).model_fields["routing_demo_mode"].default is False


@pytest.mark.asyncio
async def test_live_mode_without_imported_map_gives_clear_error_not_demo_data(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "routing_demo_mode", False)
    monkeypatch.setattr(routing_service, "_service", _live_service_without_map())
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        planned = await client.post(
            "/api/v1/routes/plan",
            json={
                "origin": {"lat": 27.6931, "lon": 85.2811},
                "destination": {"lat": 27.6907, "lon": 85.3190},
                "vehicle": "MOTORCYCLE",
            },
        )
        assert planned.status_code == 503
        assert planned.json()["detail"]["code"] == "ROAD_NETWORK_NOT_IMPORTED"
        context = await client.get("/api/v1/routing/context")
        assert context.status_code == 503
        grid = await client.get("/api/v1/risk/grid")
        assert grid.status_code == 404
        assert grid.json()["detail"]["code"] == "NO_HAZARD_DATA"
        scenario = await client.post(
            "/api/v1/routes/demo/scenario", json={"scenario": "BALKHU_CLOSURE"}
        )
        assert scenario.status_code == 404


@pytest.mark.asyncio
async def test_plan_compare_get_and_provenance() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        payload = {
            "origin": {"lat": 27.6931, "lon": 85.2811},
            "destination": {"lat": 27.6907, "lon": 85.3190},
            "mode": "SAFEST",
        }
        planned = await client.post("/api/v1/routes/plan", json=payload)
        assert planned.status_code == 200
        body = planned.json()
        assert body["geometry"]["type"] == "LineString"
        assert body["provenance"]["risk_source"] == "MODELLED_DEMO"
        fetched = await client.get(f"/api/v1/routes/{body['id']}")
        assert fetched.status_code == 200
        compared = await client.post("/api/v1/routes/compare", json=payload)
        assert compared.status_code == 200
        comparison = compared.json()
        assert comparison["fastest"]["duration_seconds"] < comparison["safest"]["duration_seconds"]
        assert comparison["comparison"]["risk_reduction_percent"] > 0
        assert comparison["safest"]["explanation"]


@pytest.mark.asyncio
async def test_invalid_coordinates_and_excessive_snap_distance() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        invalid = await client.post(
            "/api/v1/routes/plan",
            json={"origin": {"lat": 100, "lon": 85.3}, "destination": {"lat": 27.69, "lon": 85.31}},
        )
        assert invalid.status_code == 422
        distant = await client.post(
            "/api/v1/routes/plan",
            json={
                "origin": {"lat": 27.69, "lon": 85.28},
                "destination": {"lat": 28.5, "lon": 86.5},
            },
        )
        assert distant.status_code == 422
        assert distant.json()["detail"]["code"] == "SNAP_DISTANCE_EXCEEDED"


@pytest.mark.asyncio
async def test_browser_cannot_self_verify_closure() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/api/v1/routing/evidence",
            json={
                "road_segment_id": "balkhu-bridge",
                "condition": "IMPASSABLE",
                "verification_status": "VERIFIED",
            },
        )
        assert response.status_code == 422
        accepted = await client.post(
            "/api/v1/routing/evidence",
            json={"road_segment_id": "balkhu-bridge", "condition": "IMPASSABLE"},
        )
        assert accepted.status_code == 201
        assert accepted.json()["verification_status"] == "PENDING"


@pytest.mark.asyncio
async def test_verified_demo_closure_triggers_recalculation() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        payload = {
            "origin": {"lat": 27.6931, "lon": 85.2811},
            "destination": {"lat": 27.6907, "lon": 85.3190},
            "mode": "FASTEST",
        }
        initial = (await client.post("/api/v1/routes/plan", json=payload)).json()
        assert "balkhu-bridge" in {edge["physical_segment_id"] for edge in initial["road_segments"]}
        scenario = await client.post(
            "/api/v1/routes/demo/scenario", json={"scenario": "BALKHU_CLOSURE"}
        )
        assert scenario.status_code == 200
        updated = await client.post("/api/v1/routes/reroute", json={"route_id": initial["id"]})
        assert updated.status_code == 200
        body = updated.json()
        assert body["affected"] is True
        assert "balkhu-bridge" not in {
            edge["physical_segment_id"] for edge in body["route"]["road_segments"]
        }
        assert any(reason["type"] == "DYNAMIC_REROUTE" for reason in body["route"]["explanation"])


@pytest.mark.asyncio
async def test_risk_grid_is_explicitly_modelled_demo() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/risk/grid?frame=%2B3H")
        assert response.status_code == 200
        body = response.json()
        assert body["metadata"]["source"] == "MODELLED_DEMO"
        assert body["metadata"]["missing_factors"] == ["station_signal", "river_proximity"]
        assert body["features"]


@pytest.mark.asyncio
async def test_live_mode_routes_on_real_network_without_fake_risk_or_road_dump(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.routing.engine import NetworkRoutingEngine
    from app.routing.importer import network_from_extract
    from app.routing.osm_network import parse_osm_xml
    from tests.unit.test_road_network import MAIN_NODES, MAIN_WAYS, _osm

    network = network_from_extract(parse_osm_xml(_osm(MAIN_NODES, MAIN_WAYS)))
    monkeypatch.setattr(settings, "routing_demo_mode", False)
    monkeypatch.setattr(routing_service, "_service", RoutingService(NetworkRoutingEngine(network)))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        planned = await client.post(
            "/api/v1/routes/plan",
            json={
                "origin": {"lat": 27.6999, "lon": 85.3005},
                "destination": {"lat": 27.6999, "lon": 85.3055},
                "vehicle": "FOOT",
                "mode": "FASTEST",
            },
        )
        assert planned.status_code == 200
        body = planned.json()
        assert body["vehicle"] == "FOOT"
        assert body["risk_score"] is None
        assert body["data_freshness"]["state"] == "NO_HAZARD_DATA"
        assert all(segment["flood_risk"] is None for segment in body["road_segments"])
        assert body["provenance"]["topology_source"] == "OpenStreetMap"
        context = (await client.get("/api/v1/routing/context")).json()
        assert context["roads"] is None and context["presets"] == []
        assert "OpenStreetMap" in context["attribution"]
        status = (await client.get("/api/v1/routing/network")).json()
        assert status["mode"] == "live" and status["stretches"] == 4


# --- Live network: evidence trust and plan/reroute agreement --------------------------------


def _live_service(monkeypatch: pytest.MonkeyPatch, nodes: dict, ways: list) -> RoutingService:  # type: ignore[type-arg]
    from app.routing.engine import NetworkRoutingEngine
    from app.routing.importer import network_from_extract
    from app.routing.osm_network import parse_osm_xml
    from tests.unit.test_road_network import _osm

    network = network_from_extract(parse_osm_xml(_osm(nodes, ways)))
    service = RoutingService(NetworkRoutingEngine(network))
    monkeypatch.setattr(settings, "routing_demo_mode", False)
    monkeypatch.setattr(routing_service, "_service", service)
    return service


TRIP = {
    "origin": {"lat": 27.7, "lon": 85.3005},
    "destination": {"lat": 27.7, "lon": 85.3055},
    "vehicle": "CAR",
    "mode": "FASTEST",
}


def _stretches(body: dict) -> set[str]:  # type: ignore[type-arg]
    return {segment["physical_segment_id"] for segment in body["road_segments"]}


@pytest.mark.asyncio
async def test_anonymous_evidence_claiming_to_be_official_never_closes_a_road(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from datetime import UTC, datetime, timedelta

    from app.domain.enums import EvidenceStatus, RoadCondition, RoadEvidenceSource
    from app.routing.evidence import is_hard_closure
    from app.routing.osm_network import stretch_id
    from app.routing.types import EvidenceRecord
    from tests.unit.test_road_network import MAIN_NODES, MAIN_WAYS

    _live_service(monkeypatch, MAIN_NODES, MAIN_WAYS)
    middle = stretch_id([2, 3])
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        before = (await client.post("/api/v1/routes/plan", json=TRIP)).json()
        assert middle in _stretches(before)
        forged = await client.post(
            "/api/v1/routing/evidence",
            json={
                "road_segment_id": middle,
                "condition": "IMPASSABLE",
                "source_type": "MUNICIPALITY_REPORT",
                "confidence": 1.0,
            },
        )
        assert forged.status_code == 422  # the client can't name a source or confidence
        report = await client.post(
            "/api/v1/routing/evidence", json={"road_segment_id": middle, "condition": "IMPASSABLE"}
        )
        assert report.status_code == 201
        assert report.json()["source_type"] == "CITIZEN_REPORT"
        assert report.json()["verification_status"] == "PENDING"
        after = (await client.post("/api/v1/routes/plan", json=TRIP)).json()
        assert middle in _stretches(after)
        reroute = await client.post("/api/v1/routes/reroute", json={"route_id": before["id"]})
        assert reroute.json()["affected"] is False

    # Even a record that somehow says "municipality, confidence 1.0" doesn't close while PENDING.
    now = datetime.now(tz=UTC)
    pending = EvidenceRecord(
        id="forged",
        source_type=RoadEvidenceSource.MUNICIPALITY_REPORT,
        physical_segment_id=middle,
        condition=RoadCondition.IMPASSABLE,
        confidence=1.0,
        status=EvidenceStatus.PENDING,
        observed_at=now,
        expires_at=now + timedelta(hours=1),
        provenance={},
    )
    assert is_hard_closure(pending, now) is False


@pytest.mark.asyncio
async def test_plan_and_reroute_agree_on_blocked_roads_including_overlaps(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reroute used to look only at the closed stretch's own ID, so a car road drawn on top
    of a closed footway was avoided by plan but called "unaffected" by reroute."""
    from datetime import UTC, datetime, timedelta

    from app.domain.enums import EvidenceStatus, RoadCondition, RoadEvidenceSource
    from app.routing.osm_network import stretch_id
    from app.routing.types import EvidenceRecord
    from tests.unit.test_road_network import LAT, MAIN_NODES

    nodes = {**MAIN_NODES, 10: (85.3025, LAT), 11: (85.3035, LAT)}
    ways = [
        (100, [1, 2], {"highway": "residential"}),
        (105, [2, 3], {"highway": "footway"}),
        (106, [3, 4], {"highway": "residential"}),
        (101, [2, 5, 6, 3], {"highway": "residential", "name": "North Lane"}),
        (107, [2, 10, 11, 3], {"highway": "residential", "name": "Drawn twice"}),
    ]
    service = _live_service(monkeypatch, nodes, ways)
    footway, duplicate = stretch_id([2, 3]), stretch_id([2, 10, 11, 3])
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        before = (await client.post("/api/v1/routes/plan", json=TRIP)).json()
        assert duplicate in _stretches(before)
        now = datetime.now(tz=UTC)
        service.evidence["official"] = EvidenceRecord(
            id="official",
            source_type=RoadEvidenceSource.MUNICIPALITY_REPORT,
            physical_segment_id=footway,
            condition=RoadCondition.IMPASSABLE,
            confidence=None,
            status=EvidenceStatus.VERIFIED,
            observed_at=now,
            expires_at=now + timedelta(hours=1),
            provenance={},
        )
        planned = (await client.post("/api/v1/routes/plan", json=TRIP)).json()
        rerouted = (
            await client.post("/api/v1/routes/reroute", json={"route_id": before["id"]})
        ).json()
        assert duplicate not in _stretches(planned)
        assert rerouted["affected"] is True
        assert _stretches(rerouted["route"]) == _stretches(planned)
