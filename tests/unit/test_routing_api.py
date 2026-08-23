"""API-level routing flow tests using the deterministic demo engine."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.main import app
from app.routing.service import get_routing_service


@pytest.fixture(autouse=True)
def reset_routing_service() -> None:
    get_routing_service.cache_clear()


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
                "source_type": "CITIZEN_REPORT",
                "verification_status": "VERIFIED",
            },
        )
        assert response.status_code == 422
        accepted = await client.post(
            "/api/v1/routing/evidence",
            json={
                "road_segment_id": "balkhu-bridge",
                "condition": "IMPASSABLE",
                "source_type": "CITIZEN_REPORT",
            },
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
