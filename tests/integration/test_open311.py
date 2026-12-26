"""Open311 GeoReport v2: read-only, public incidents only, no personal data."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from app.domain.enums import IncidentStatus, PublicVisibilityState, UserRole
from app.domain.models import Incident
from tests.integration.response_helpers import Response

BASE = "/api/v1/open311/v2"
PUBLIC = PublicVisibilityState.VERIFIED_PUBLIC


async def _make_public(flow: Response, incident: Incident, **fields: Any) -> None:
    await flow.set_status(incident, incident.status, public_visibility_status=PUBLIC, **fields)


async def _requests(flow: Response, query: str = "") -> list[dict[str, Any]]:
    code = flow.city.municipality_id.hex
    response = await flow.city.client.get(f"{BASE}/requests.json?jurisdiction_id={code}{query}")
    assert response.status_code == 200, response.text
    return response.json()


async def test_services_list_every_category() -> None:
    import httpx

    from app.api.main import app
    from app.domain.enums import IncidentCategory

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get(f"{BASE}/services.json")
    assert response.status_code == 200
    services = response.json()
    assert {s["service_code"] for s in services} == set(IncidentCategory.values())
    assert {"service_code", "service_name", "description", "metadata", "type", "group"} <= set(
        services[0]
    )


async def test_only_public_incidents_are_listed_and_nothing_personal(flow: Response) -> None:
    public = await flow.new_incident()
    await flow.new_incident(metres_north=500)  # stays private
    await _make_public(flow, public)

    [item] = await _requests(flow)
    assert item["service_request_id"] == str(public.id)
    assert (item["service_code"], item["status"]) == ("POTHOLE", "open")
    assert item["agency_responsible"] is None  # a draft suggestion is not announced
    assert (round(item["lat"], 3), item["long"]) == (27.717, 85.324)
    raw = str(item)
    assert "test report" not in raw  # the reporter's own words
    assert str(flow.city.users[UserRole.CITIZEN]) not in raw
    assert set(item) >= {"requested_datetime", "updated_datetime", "description", "media_url"}


async def test_suppressed_and_dismissed_incidents_are_hidden(flow: Response) -> None:
    suppressed = await flow.new_incident()
    await flow.set_status(
        suppressed, suppressed.status, public_visibility_status=PublicVisibilityState.SUPPRESSED
    )
    dismissed = await flow.new_incident(metres_north=500)
    await _make_public(flow, dismissed)
    await flow.set_status(dismissed, IncidentStatus.DISMISSED)
    assert await _requests(flow) == []
    for incident in (suppressed, dismissed):
        response = await flow.city.client.get(f"{BASE}/requests/{incident.id}.json")
        assert response.status_code == 404


async def test_filters_and_the_default_window(flow: Response) -> None:
    pothole = await flow.new_incident()
    dumping = await flow.new_incident(metres_north=500, category="ILLEGAL_DUMPING")
    old = await flow.new_incident(metres_north=1000)
    for incident in (pothole, dumping):
        await _make_public(flow, incident)
    await _make_public(flow, old, first_seen_at=datetime.now(UTC) - timedelta(days=120))
    await flow.set_status(dumping, IncidentStatus.RESOLVED, resolved_at=datetime.now(UTC))

    everything = {i["service_request_id"] for i in await _requests(flow)}
    assert everything == {str(pothole.id), str(dumping.id)}  # 120 days ago is outside 90
    assert [i["service_code"] for i in await _requests(flow, "&service_code=ILLEGAL_DUMPING")] == [
        "ILLEGAL_DUMPING"
    ]
    assert [i["status"] for i in await _requests(flow, "&status=closed")] == ["closed"]
    assert [i["service_request_id"] for i in await _requests(flow, "&status=open")] == [
        str(pothole.id)
    ]
    start = (datetime.now(UTC) - timedelta(days=200)).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert len(await _requests(flow, f"&start_date={start}")) == 3
    by_id = await _requests(flow, f"&service_request_id={old.id}")
    assert [i["service_request_id"] for i in by_id] == [str(old.id)]


async def test_agency_shows_only_an_officials_choice(flow: Response) -> None:
    incident = await flow.new_incident()
    await _make_public(flow, incident)
    chosen = await flow.post(
        UserRole.MUNICIPAL_OPERATOR,
        f"/incidents/{incident.id}/responsible-office",
        {"office": "WARD_OFFICE", "reason": "ward handles it"},
    )
    assert chosen.status_code == 200
    [item] = await _requests(flow)
    assert item["agency_responsible"] == "Ward Office"
    one = await flow.city.client.get(f"{BASE}/requests/{incident.id}.json")
    assert [r["service_request_id"] for r in one.json()] == [str(incident.id)]


async def test_it_is_read_only_and_rejects_bad_input(flow: Response) -> None:
    client = flow.city.client
    assert (await client.post(f"{BASE}/requests.json", json={})).status_code == 405
    assert (await client.get(f"{BASE}/requests.json?service_code=MOON")).status_code == 400
    assert (await client.get(f"{BASE}/requests.json?status=pending")).status_code == 400
    assert (await client.get(f"{BASE}/requests.json?service_request_id=abc")).status_code == 400


async def test_discovery_and_service_definitions(flow: Response) -> None:
    client = flow.city.client
    discovery = (await client.get(f"{BASE}/discovery.json")).json()
    [endpoint] = discovery["endpoints"]
    assert endpoint["specification"] == "http://wiki.open311.org/GeoReport_v2"
    assert endpoint["url"].endswith("/api/v1/open311/v2")
    assert endpoint["formats"] == ["application/json"]

    pothole = await client.get(f"{BASE}/services/POTHOLE.json")
    assert pothole.json() == {"service_code": "POTHOLE", "attributes": []}
    moon = await client.get(f"{BASE}/services/MOON.json")
    assert moon.status_code == 404
    assert moon.json() == [{"code": 404, "description": "Unknown service_code: MOON"}]


async def test_errors_use_the_georeport_form_and_jurisdiction_is_checked(flow: Response) -> None:
    client = flow.city.client
    bad = await client.get(f"{BASE}/requests.json?status=pending")
    assert bad.json() == [{"code": 400, "description": "status must be open, closed or both"}]
    nowhere = await client.get(f"{BASE}/services.json?jurisdiction_id=atlantis")
    assert nowhere.status_code == 404
    assert nowhere.json()[0]["description"] == "Unknown jurisdiction_id: atlantis"
    not_an_id = await client.get(f"{BASE}/requests/abc.json")
    assert not_an_id.status_code == 404 and not_an_id.json()[0]["code"] == 404

    incident = await flow.new_incident()
    await _make_public(flow, incident)
    code = flow.city.municipality_id.hex
    here = await client.get(f"{BASE}/requests/{incident.id}.json?jurisdiction_id={code}")
    assert here.status_code == 200 and here.json()[0]["service_request_id"] == str(incident.id)
    services = await client.get(f"{BASE}/services.json?jurisdiction_id={code}")
    assert services.status_code == 200
