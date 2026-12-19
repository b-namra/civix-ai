"""GPS road reports are linked to the nearest stretch in range, and say how the road is now."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.main import app
from app.domain.enums import IncidentCategory, RoadCondition, UserRole
from app.infrastructure.config import settings
from app.roadevidence.linking import LinkReason, condition_for, link_point
from app.roadevidence.rules import Params
from app.routing.osm_network import stretch_id
from app.security.auth import optional_principal
from app.security.rbac import Principal
from tests.unit.test_road_network import LAT, MAIN_NODES, MAIN_WAYS
from tests.unit.test_routing_api import _live_service

MIDDLE = stretch_id([2, 3])  # B-C, from 85.302 to 85.304 along LAT
URL = "/api/v1/routing/evidence"
SETTLED = datetime(2025, 1, 1, tzinfo=UTC)
#: About 11 m north of the middle of B-C.
NEAR_BC = {"latitude": LAT + 0.0001, "longitude": 85.303}
#: About 1.1 km north of everything.
FAR = {"latitude": LAT + 0.01, "longitude": 85.303}


@pytest.fixture(autouse=True)
def _setup(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(settings, "trusted_proxy_hops", 1)
    yield
    app.dependency_overrides.clear()


def _as(user: uuid.UUID | None) -> None:
    if user is None:
        app.dependency_overrides.pop(optional_principal, None)
        return
    principal = Principal(
        user_id=user, role=UserRole.CITIZEN, municipality_id=None, account_created_at=SETTLED
    )
    app.dependency_overrides[optional_principal] = lambda: principal


async def _post(client: AsyncClient, body: dict, user: uuid.UUID | None, n: int = 1) -> dict:  # type: ignore[type-arg]
    _as(user)
    response = await client.post(URL, json=body, headers={"X-Forwarded-For": f"198.51.100.{n}"})
    return {"status": response.status_code, **response.json()}


@pytest.mark.asyncio
async def test_a_gps_report_is_linked_to_the_nearest_road_and_returns_its_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _live_service(monkeypatch, MAIN_NODES, MAIN_WAYS)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        first = await _post(client, {**NEAR_BC, "condition": "IMPASSABLE"}, uuid.uuid4(), 1)
        assert first["status"] == 201, first
        assert (first["road_stretch_id"], first["road_segment_id"]) == (MIDDLE, MIDDLE)
        assert first["road_status"] == "caution"  # one citizen
        assert first["road_link"]["reason"] == "LINKED"
        assert 5 < first["road_link"]["distance_m"] < 20
        second = await _post(client, {**NEAR_BC, "condition": "IMPASSABLE"}, uuid.uuid4(), 2)
        assert second["road_status"] == "likely_blocked"  # two independent citizens

        # Anonymous: linked and stored, but not counted, and it says so.
        anonymous = await _post(client, {**NEAR_BC, "condition": "PASSABLE"}, None, 3)
        assert anonymous["status"] == 201
        assert anonymous["provenance"]["counted"] is False
        assert anonymous["road_status"] == "likely_blocked"


@pytest.mark.asyncio
async def test_a_road_report_far_from_any_road_is_refused_with_the_reason(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _live_service(monkeypatch, MAIN_NODES, MAIN_WAYS)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        far = await _post(client, {**FAR, "condition": "IMPASSABLE"}, uuid.uuid4())
        neither = await _post(client, {"condition": "IMPASSABLE"}, uuid.uuid4())
        half = await _post(client, {"latitude": LAT, "condition": "IMPASSABLE"}, uuid.uuid4())
    assert far["status"] == 422 and far["detail"]["code"] == "NO_ROAD_WITHIN_RANGE"
    assert "40 m" in far["detail"]["message"]
    assert neither["status"] == 422 and half["status"] == 422
    assert service.evidence_board.repository.items == []  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_the_snap_distance_comes_from_the_rules_params(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _live_service(monkeypatch, MAIN_NODES, MAIN_WAYS)
    near = await link_point(service, NEAR_BC["latitude"], NEAR_BC["longitude"], Params())
    assert near.reason is LinkReason.LINKED and near.road_stretch_id == MIDDLE
    tight = await link_point(
        service, NEAR_BC["latitude"], NEAR_BC["longitude"], Params(report_snap_max_m=5.0)
    )
    assert tight.reason is LinkReason.NO_ROAD_WITHIN_RANGE and tight.road_stretch_id is None
    assert "5 m" in tight.message()


def test_what_a_civic_report_says_about_the_road() -> None:
    assert condition_for(IncidentCategory.FALLEN_TREE, None) is RoadCondition.IMPASSABLE
    assert condition_for(IncidentCategory.WATERLOGGING, None) is RoadCondition.DIFFICULT
    assert condition_for(IncidentCategory.ILLEGAL_DUMPING, None) is None
    assert condition_for(None, None) is None
    # What the person says wins over the category.
    stated = condition_for(IncidentCategory.FALLEN_TREE, RoadCondition.PASSABLE)
    assert stated is RoadCondition.PASSABLE


@pytest.mark.asyncio
async def test_rain_status_is_unavailable_without_a_live_feed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _live_service(monkeypatch, MAIN_NODES, MAIN_WAYS)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        body = (await client.get("/api/v1/routing/rain")).json()
    assert body["available"] is False and body["source"] == "open-meteo"
    assert "CC BY 4.0" in body["attribution"]
