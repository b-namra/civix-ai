"""Place search against a real PostGIS database with pg_trgm.

The test replaces the places inside one transaction that is rolled back, so
the imported places are untouched.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator

import httpx
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.infrastructure.database import get_db
from app.places.importer import write_places
from app.places.osm_places import Place, normalise
from tests.conftest import _require_db_url


def _place(
    pid: str, name: str, kind: str, label: str, lat: float, lon: float, **kw: object
) -> Place:
    ne = kw.get("name_ne")
    search = " | ".join(normalise(v) for v in (name, ne) if isinstance(v, str))
    return Place(
        id=pid,
        name=name,
        name_en=name,
        name_ne=ne if isinstance(ne, str) else None,
        kind=kind,
        label=label,
        importance=int(kw.get("importance", 5)),  # type: ignore[call-overload]
        lon=lon,
        lat=lat,
        search_text=search,
        osm_ref=pid,
    )


PLACES = [
    _place("n1", "Koteshwor Chowk", "junction", "Junction", 27.6787, 85.3494, name_ne="कोटेश्वर चोक"),
    _place("n2", "Thapathali", "area", "Area", 27.6906, 85.3196),
    _place("r1", "Bir Hospital", "hospital", "Hospital", 27.7051, 85.3136, name_ne="वीर अस्पताल"),
    # Two separate roads with the same name, far apart.
    _place("road-a", "Ring Road", "road", "Main road", 27.6939, 85.2811),
    _place("road-b", "Ring Road", "road", "Main road", 27.7206, 85.3533),
    _place("n3", "Kalanki English School", "school", "School", 27.6930, 85.2820),
]


@pytest_asyncio.fixture
async def client() -> AsyncGenerator[httpx.AsyncClient, None]:
    from app.api.main import app

    engine = create_async_engine(_require_db_url(), poolclass=NullPool)
    connection = await engine.connect()
    outer = await connection.begin()
    factory = async_sessionmaker(
        bind=connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
    )
    async with factory() as session:
        await write_places(session, PLACES, import_version="test", osm_base=None)
        await session.commit()

    async def _db() -> AsyncGenerator[AsyncSession, None]:
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db] = _db
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
            yield c
    finally:
        app.dependency_overrides.pop(get_db, None)
        await outer.rollback()
        await connection.close()
        await engine.dispose()


async def _names(client: httpx.AsyncClient, **params: object) -> list[str]:
    response = await client.get("/api/v1/places/search", params=params)
    assert response.status_code == 200, response.text
    return [hit["name"] for hit in response.json()]


async def test_spelling_mistakes_still_find_the_place(client: httpx.AsyncClient) -> None:
    assert (await _names(client, q="koteswor"))[0] == "Koteshwor Chowk"
    assert (await _names(client, q="thapatali"))[0] == "Thapathali"
    assert (await _names(client, q="bir hosp"))[0] == "Bir Hospital"


async def test_nepali_names_are_searched(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/places/search", params={"q": "कोटेस्वर"})
    hit = response.json()[0]
    assert hit["name"] == "Koteshwor Chowk"
    assert hit["secondary_name"] == "कोटेश्वर चोक"
    assert (await _names(client, q="वीर अस्पताल"))[0] == "Bir Hospital"


async def test_nearby_results_rank_higher_and_duplicates_collapse(
    client: httpx.AsyncClient,
) -> None:
    west = (
        await client.get(
            "/api/v1/places/search", params={"q": "ring road", "lat": 27.6935, "lon": 85.2815}
        )
    ).json()
    east = (
        await client.get(
            "/api/v1/places/search", params={"q": "ring road", "lat": 27.7200, "lon": 85.3530}
        )
    ).json()
    assert [h["name"] for h in west].count("Ring Road") == 1
    assert west[0]["lon"] < 85.3 < east[0]["lon"]
    assert west[0]["distance_m"] < 1000


async def test_nothing_made_up_for_unknown_text_and_status(client: httpx.AsyncClient) -> None:
    assert await _names(client, q="zzqx") == []
    status = (await client.get("/api/v1/places/status")).json()
    assert status["places"] == len(PLACES)
    near = (
        await client.get("/api/v1/places/nearest", params={"lat": 27.7050, "lon": 85.3137})
    ).json()
    assert near["name"] == "Bir Hospital"
    assert (
        await client.get("/api/v1/places/nearest", params={"lat": 27.60, "lon": 85.50})
    ).json() is None
    await client.get("/api/v1/places/search", params={"q": "x"})  # one letter is fine
    bad = await client.get("/api/v1/places/search", params={"q": "a", "lat": 10, "lon": 85})
    assert bad.status_code == 422


async def test_like_wildcards_in_the_query_are_plain_text(client: httpx.AsyncClient) -> None:
    assert await _names(client, q="%") == []
    assert await _names(client, q="_") == []
