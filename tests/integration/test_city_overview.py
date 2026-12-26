# ruff: noqa: F811  (the `world` fixture is imported from the road-update tests)
"""GET /overview end to end: no cell under 3 and nothing about one incident or person,
the 72-hour window for scheduled closures, and a forecast feed that is down."""

from __future__ import annotations

import json
import math
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from geoalchemy2 import WKTElement

from app.domain.core_models import Alert, User
from app.domain.enums import (
    ApprovalState,
    IncidentCategory,
    IncidentStatus,
    PublicVisibilityState,
    UserRole,
)
from app.domain.models import Incident
from app.overview import forecast
from app.overview.build import overview_cache
from app.overview.forecast import ForecastCache
from app.overview.heatmap import Grid
from app.rain.grid import cells
from tests.integration.test_road_updates_api import World, _closure, _main, world  # noqa: F401

pytestmark = pytest.mark.asyncio

URL = "/api/v1/overview"
SECRET = "only-in-the-private-record"


def _forecast(handler: Any) -> ForecastCache:
    transport = httpx.MockTransport(handler)
    return ForecastCache(client_factory=lambda: httpx.AsyncClient(transport=transport))


def _dry(request: httpx.Request) -> httpx.Response:
    now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    times = [(now + timedelta(hours=h + 1)).strftime("%Y-%m-%dT%H:%M") for h in range(24)]
    place = {"hourly": {"time": times, "precipitation": [0.0] * 24}}
    return httpx.Response(200, json=[place] * len(cells()))


@pytest.fixture(autouse=True)
def _fresh() -> Any:
    overview_cache.clear()
    forecast.reset_forecast_cache(_forecast(_dry))
    yield
    overview_cache.clear()
    forecast.reset_forecast_cache()


def _cell_centre(row: int, col: int) -> tuple[float, float]:
    grid = Grid.from_settings()
    return (row + 0.5) * grid.dlat, (col + 0.5) * grid.dlon


def _cell_of(lat: float, lon: float) -> str:
    grid = Grid.from_settings()
    return f"g{math.floor(lat / grid.dlat)}_{math.floor(lon / grid.dlon)}"


async def _incident(
    world: World,
    lat: float,
    lon: float,
    *,
    category: IncidentCategory = IncidentCategory.POTHOLE,
    visibility: PublicVisibilityState = PublicVisibilityState.VERIFIED_PUBLIC,
    status: IncidentStatus = IncidentStatus.VERIFIED,
    seen: datetime | None = None,
) -> uuid.UUID:
    async with world.factory() as db:
        row = Incident(
            id=uuid.uuid4(),
            municipality_id=await world.municipality("A"),
            canonical_category=category,
            subtype=SECRET,
            location=WKTElement(f"POINT({lon} {lat})", srid=4326),
            status=status,
            public_visibility_status=visibility,
            last_seen_at=seen or datetime.now(UTC),
        )
        db.add(row)
        await db.commit()
        return row.id


async def test_heatmap_hides_small_cells_and_names_no_incident_or_person(world: World) -> None:
    # Far from the valley, so no other rows share these cells.
    lat_a, lon_a = _cell_centre(8500, 25000)
    lat_b, lon_b = _cell_centre(8502, 25000)
    ids = [
        await _incident(world, lat_a + 0.0003 * (i + 1), lon_a, category=cat)
        for i, cat in enumerate(
            [IncidentCategory.POTHOLE, IncidentCategory.POTHOLE, IncidentCategory.FLOOD]
        )
    ]
    # Cell B has two public, open incidents; the private, resolved and old ones don't count.
    ids += [await _incident(world, lat_b, lon_b), await _incident(world, lat_b, lon_b + 1e-4)]
    ids.append(
        await _incident(world, lat_b, lon_b, visibility=PublicVisibilityState.PRIVATE_REVIEW)
    )
    ids.append(
        await _incident(
            world,
            lat_b,
            lon_b,
            status=IncidentStatus.RESOLVED,
            visibility=PublicVisibilityState.RESOLVED_PUBLIC,
        )
    )
    ids.append(await _incident(world, lat_b, lon_b, seen=datetime.now(UTC) - timedelta(days=10)))
    async with world.factory() as db:
        db.add(
            User(
                id=uuid.uuid4(),
                external_subject=f"test:{uuid.uuid4().hex[:8]}",
                role=UserRole.CITIZEN,
                display_name="Reporter Sita Example",
                is_active=True,
            )
        )
        await db.commit()

    response = await world.client.get(URL)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "public, max-age=60"
    body = response.json()
    heat = body["heatmap"]
    assert heat["min_cell_count"] == 3
    assert all(cell["count"] >= 3 for cell in heat["cells"])
    by_id = {cell["cell_id"]: cell for cell in heat["cells"]}
    cell_a = by_id[_cell_of(lat_a, lon_a)]
    assert cell_a["count"] == 3 and cell_a["by_category"] == {"FLOOD": 1, "POTHOLE": 2}
    assert _cell_of(lat_b, lon_b) not in by_id
    for cell in heat["cells"]:
        assert set(cell) == {"cell_id", "center", "bounds", "count", "by_category", "intensity"}

    text = json.dumps(body)
    for incident_id in ids:
        assert str(incident_id) not in text
    assert SECRET not in text and "Sita" not in text
    for i in range(3):  # no incident's own coordinates
        assert f"{lat_a + 0.0003 * (i + 1):.5f}" not in text

    # The old incident is back in a 30-day window, which makes cell B 3.
    wide = (await world.client.get(URL, params={"window": "30d"})).json()["heatmap"]
    assert {c["cell_id"]: c["count"] for c in wide["cells"]}[_cell_of(lat_b, lon_b)] == 3
    # A category filter applies the same floor: only 2 potholes in cell A.
    potholes = (await world.client.get(URL, params={"category": "POTHOLE"})).json()["heatmap"]
    assert _cell_of(lat_a, lon_a) not in {c["cell_id"] for c in potholes["cells"]}


async def test_scheduled_closures_are_the_ones_starting_within_72_hours(world: World) -> None:
    _, ab, bc, cd = _main()
    officer = await world.token(UserRole.MUNICIPAL_OPERATOR)
    url = "/api/v1/official/road-updates"
    now = datetime.now(UTC)

    async def create(stretch: str, starts_in: timedelta | None, **extra: Any) -> str:
        payload = _closure(stretch, **extra)
        if starts_in is not None:
            payload["starts_at"] = (now + starts_in).isoformat()
        created = await world.client.post(url, json=payload, headers=officer)
        assert created.status_code == 201, created.text
        return str(created.json()["id"])

    soon = await create(ab, timedelta(hours=10))
    # it ends before the next one on the same road starts, so the two do not overlap
    edge = await create(
        cd, timedelta(hours=71), expected_end_at=(now + timedelta(hours=75)).isoformat()
    )
    await create(cd, timedelta(hours=80))  # outside the window
    await create(bc, None)  # active now: a closed road, not an upcoming one

    body = (await world.client.get(URL)).json()
    upcoming = body["warnings"]["scheduled_closures"]
    assert upcoming["within_hours"] == 72
    assert [item["id"] for item in upcoming["items"]] == [soon, edge]
    item = upcoming["items"][0]
    assert item["kind"] == "CLOSED" and item["cause"] == "CONSTRUCTION"
    assert "note" not in item and "created_by" not in item
    assert "Pipe work" not in json.dumps(body)  # the official's note stays private

    closed = body["roads"]["statuses"]["CLOSED"]
    assert closed["count"] == 1 and closed["km"] > 0
    [feature] = body["roads"]["layer"]["features"]
    assert (feature["id"], feature["properties"]["status"]) == (bc, "CLOSED")

    [area] = [a for a in body["areas"] if a["municipality"] and a["municipality"]["name"] == "A"]
    assert area["active_warnings"]["scheduled_closures"] == 2
    assert area["roads_not_ok"]["by_status"] == {"CLOSED": 1}
    assert area["wards_loaded"] is False and area["wards"] is None

    light = (await world.client.get(URL, params={"include_layer": "false"})).json()
    assert light["roads"]["layer"] is None


async def test_a_forecast_feed_that_is_down_is_said_and_the_rest_still_answers(
    world: World,
) -> None:
    def down(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="maintenance")

    forecast.reset_forecast_cache(_forecast(down))
    async with world.factory() as db:
        incident = Incident(
            id=uuid.uuid4(),
            municipality_id=await world.municipality("A"),
            canonical_category=IncidentCategory.FLOOD,
            public_visibility_status=PublicVisibilityState.PUBLIC_ALERT,
            status=IncidentStatus.VERIFIED,
        )
        db.add(incident)
        await db.flush()
        db.add(
            Alert(
                id=uuid.uuid4(),
                incident_id=incident.id,
                draft_text="Flooding by the river. Avoid the low road.",
                generated_by="test",
                approval_state=ApprovalState.PUBLISHED,
                published_at=datetime.now(UTC) - timedelta(minutes=5),
                expires_at=datetime.now(UTC) + timedelta(hours=3),
                severity=0.7,
                channels=[],
            )
        )
        await db.commit()

    response = await world.client.get(URL)
    assert response.status_code == 200, response.text
    body = response.json()
    rain = body["warnings"]["rain_forecast"]
    assert rain["available"] is False and rain["warnings"] == []
    assert rain["message"] == forecast.UNAVAILABLE
    assert body["sources"]["rain_forecast"]["available"] is False
    assert body["sources"]["rain_forecast"]["last_success_at"] is None
    [alert] = body["warnings"]["official_alerts"]
    assert alert["body"] == "Flooding by the river. Avoid the low road."
    assert "incident_id" not in alert
    assert {"generated_at", "sources", "heatmap", "roads", "warnings", "areas"} <= set(body)
    assert {"incidents", "rain", "risk_table", "rain_forecast"} <= set(body["sources"])


async def test_forecast_rain_above_the_threshold_is_labelled_not_predicted(world: World) -> None:
    grid = cells()

    def wet(request: httpx.Request) -> httpx.Response:
        now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
        times = [(now + timedelta(hours=h + 1)).strftime("%Y-%m-%dT%H:%M") for h in range(24)]
        places = [{"hourly": {"time": times, "precipitation": [0.0] * 24}} for _ in grid]
        places[0] = {"hourly": {"time": times, "precipitation": [11.0] * 3 + [0.0] * 21}}
        return httpx.Response(200, json=places)

    forecast.reset_forecast_cache(_forecast(wet))
    body = (await world.client.get(URL)).json()
    rain = body["warnings"]["rain_forecast"]
    assert rain["available"] is True
    [warning] = rain["warnings"]
    assert warning["label"] == "forecast rain above reporting threshold"
    assert warning["cell_id"] == grid[0].cell_id and warning["peak_3h_mm"] == 33.0
    assert "flood prediction" not in warning["label"]
