"""Official login and road updates against a real PostGIS database.

Each test runs inside one outer transaction that is rolled back at the end,
so no test official or test closure is ever left in the database.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.api.routes import official_auth
from app.domain.core_models import Municipality, User
from app.domain.enums import RoutingMode, UserRole, Vehicle
from app.domain.models import OfficialCredential
from app.infrastructure.config import settings
from app.infrastructure.database import get_db
from app.roadevidence.reporting import MemoryRateLimiter
from app.routing import service as routing_service
from app.routing.engine import NetworkRoutingEngine
from app.routing.road_updates import RoadUpdateStore
from app.routing.service import RoutingService
from app.security.passwords import hash_password
from tests.conftest import _require_db_url
from tests.unit.test_road_network import MAIN_NODES, MAIN_WAYS, _main, _network, _pt, _segments

PASSWORD = "correct horse battery"
FROM, TO = _pt(85.3005), _pt(85.3055)


class World:
    def __init__(self, client: httpx.AsyncClient, factory: Any, service: RoutingService) -> None:
        self.client = client
        self.factory = factory
        self.service = service
        self.municipalities: dict[str, uuid.UUID] = {}

    async def municipality(self, code: str) -> uuid.UUID:
        if code not in self.municipalities:
            async with self.factory() as db:
                row = Municipality(id=uuid.uuid4(), code=f"test-{uuid.uuid4().hex[:8]}", name=code)
                db.add(row)
                await db.commit()
                self.municipalities[code] = row.id
        return self.municipalities[code]

    async def official(self, role: UserRole, municipality: str | None = "A") -> str:
        """Create a user with a password; return the username."""
        username = f"t{uuid.uuid4().hex[:10]}"
        mid = await self.municipality(municipality) if municipality else None
        async with self.factory() as db:
            user = User(
                id=uuid.uuid4(),
                external_subject=f"test:{username}",
                municipality_id=mid,
                role=role,
                display_name=f"Officer {username}",
                is_active=True,
            )
            db.add(user)
            await db.flush()
            db.add(
                OfficialCredential(
                    user_id=user.id,
                    username=username,
                    password_hash=hash_password(PASSWORD),
                    failed_attempts=0,
                    password_changed_at=datetime.now(tz=UTC) - timedelta(minutes=1),
                )
            )
            await db.commit()
        return username

    async def login(self, username: str, password: str = PASSWORD) -> httpx.Response:
        return await self.client.post(
            "/api/v1/auth/official/login", json={"username": username, "password": password}
        )

    async def token(self, role: UserRole, municipality: str | None = "A") -> dict[str, str]:
        response = await self.login(await self.official(role, municipality))
        assert response.status_code == 200, response.text
        return {"Authorization": f"Bearer {response.json()['token']}"}


@pytest_asyncio.fixture
async def world(monkeypatch: pytest.MonkeyPatch) -> AsyncGenerator[World, None]:
    from app.api.main import app

    engine = create_async_engine(_require_db_url(), poolclass=NullPool)
    connection = await engine.connect()
    outer = await connection.begin()
    factory = async_sessionmaker(
        bind=connection,
        expire_on_commit=False,
        autoflush=False,
        join_transaction_mode="create_savepoint",
    )
    # Ignore any real road updates: only this test's rows are visible as "new".
    await connection.execute(text("SET LOCAL lock_timeout = '5s'"))

    async def _db() -> AsyncGenerator[AsyncSession, None]:
        async with factory() as session:
            yield session

    store = RoadUpdateStore.from_factory(factory)
    service = RoutingService(NetworkRoutingEngine(_network(MAIN_NODES, MAIN_WAYS)), updates=store)
    monkeypatch.setattr(routing_service, "_service", service)
    monkeypatch.setattr(settings, "routing_demo_mode", False)
    monkeypatch.setattr(settings, "road_updates_refresh_seconds", 3600.0)
    # A fresh sign-in counter for each test, so logins in one test don't limit the next.
    signin_limiter = MemoryRateLimiter()
    app.dependency_overrides[official_auth.get_signin_limiter] = lambda: signin_limiter
    app.dependency_overrides[get_db] = _db
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            yield World(client, factory, service)
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(official_auth.get_signin_limiter, None)
        await outer.rollback()
        await connection.close()
        await engine.dispose()


def _closure(stretch: str, **extra: Any) -> dict[str, Any]:
    return {
        "kind": "CLOSED",
        "cause": "CONSTRUCTION",
        "segments": [{"stretch_id": stretch, "direction": "BOTH"}],
        "note": "Pipe work by the municipality",
        **extra,
    }


@pytest.mark.asyncio
async def test_anonymous_citizens_and_viewers_cannot_create_closures(world: World) -> None:
    _, _, bc, _ = _main()
    url = "/api/v1/official/road-updates"
    assert (await world.client.post(url, json=_closure(bc))).status_code == 401
    bad = {"Authorization": "Bearer not-a-real-token"}
    assert (await world.client.post(url, json=_closure(bc), headers=bad)).status_code == 401

    # There is one login. A citizen can sign in, but their role grants no closure rights.
    citizen = await world.token(UserRole.CITIZEN)
    response = await world.client.post(url, json=_closure(bc), headers=citizen)
    assert response.status_code == 403

    viewer = await world.token(UserRole.MUNICIPAL_VIEWER)
    response = await world.client.post(url, json=_closure(bc), headers=viewer)
    assert response.status_code == 403
    assert not world.service.updates.updates  # type: ignore[union-attr]


@pytest.mark.asyncio
async def test_official_cannot_change_another_municipalitys_update(world: World) -> None:
    _, _, bc, _ = _main()
    mine = await world.token(UserRole.MUNICIPAL_OPERATOR, "A")
    theirs = await world.token(UserRole.MUNICIPAL_OPERATOR, "B")
    created = await world.client.post(
        "/api/v1/official/road-updates", json=_closure(bc), headers=mine
    )
    assert created.status_code == 201, created.text
    update = created.json()
    assert update["created_by"].startswith("Officer")

    for path, body in (
        (f"/{update['id']}/end", {"version": 1}),
        (f"/{update['id']}/extend", {"version": 1, "expected_end_at": "2030-01-01T00:00:00Z"}),
    ):
        response = await world.client.post(
            f"/api/v1/official/road-updates{path}", json=body, headers=theirs
        )
        assert response.status_code == 403
        assert response.json()["detail"]["code"] == "OTHER_MUNICIPALITY"
    edit = await world.client.patch(
        f"/api/v1/official/road-updates/{update['id']}",
        json={"version": 1, "note": "hijacked"},
        headers=theirs,
    )
    assert edit.status_code == 403
    listed = await world.client.get("/api/v1/official/road-updates", headers=theirs)
    assert listed.json() == []
    # Creating "for" another municipality is refused too.
    sneaky = _closure(bc, municipality_id=str(await world.municipality("A")))
    response = await world.client.post("/api/v1/official/road-updates", json=sneaky, headers=theirs)
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_closure_survives_restart_has_history_and_cannot_be_deleted(world: World) -> None:
    _, ab, bc, cd = _main()
    headers = await world.token(UserRole.MUNICIPAL_OPERATOR)
    created = (
        await world.client.post("/api/v1/official/road-updates", json=_closure(bc), headers=headers)
    ).json()
    plan = await world.service.plan(FROM, TO, RoutingMode.FASTEST, vehicle=Vehicle.CAR)
    assert bc not in _segments(plan)

    extended = await world.client.post(
        f"/api/v1/official/road-updates/{created['id']}/extend",
        json={"version": 1, "expected_end_at": "2030-01-01T00:00:00Z", "reason": "More work"},
        headers=headers,
    )
    assert extended.status_code == 200 and extended.json()["version"] == 2
    stale = await world.client.post(
        f"/api/v1/official/road-updates/{created['id']}/end", json={"version": 1}, headers=headers
    )
    assert stale.status_code == 409

    # "Restart": a brand-new store and service read only from the database.
    store = RoadUpdateStore.from_factory(world.factory)
    restarted = RoutingService(NetworkRoutingEngine(_network(MAIN_NODES, MAIN_WAYS)), updates=store)
    after = await restarted.plan(FROM, TO, RoutingMode.FASTEST, vehicle=Vehicle.CAR)
    assert bc not in _segments(after)

    history = await world.client.get(
        f"/api/v1/official/road-updates/{created['id']}/history", headers=headers
    )
    assert [event["action"] for event in history.json()] == ["CREATED", "EXTENDED"]

    async with world.factory() as db:
        with pytest.raises(DBAPIError):
            await db.execute(text("DELETE FROM road_updates WHERE id = :id"), {"id": created["id"]})
        await db.rollback()
    async with world.factory() as db:
        with pytest.raises(DBAPIError):
            await db.execute(text("UPDATE road_update_events SET reason = 'x'"))
        await db.rollback()


@pytest.mark.asyncio
async def test_closure_expires_on_time_and_public_view_hides_names(world: World) -> None:
    _, ab, bc, cd = _main()
    headers = await world.token(UserRole.MUNICIPAL_OPERATOR)
    ends = datetime.now(tz=UTC) + timedelta(seconds=2)
    created = await world.client.post(
        "/api/v1/official/road-updates",
        json=_closure(bc, expected_end_at=ends.isoformat()),
        headers=headers,
    )
    assert created.status_code == 201, created.text
    public = (await world.client.get("/api/v1/road-updates/public")).json()
    assert len(public) == 1
    assert "note" not in public[0] and "created_by" not in public[0]
    assert public[0]["cause"] == "CONSTRUCTION"
    board = await world.service.conditions()
    assert not board.condition_at(bc, True, datetime.now(tz=UTC), Vehicle.CAR).passable
    # A car reaches that stretch about 24 s in, after the closure ends, so it may use it.
    route = await world.service.plan(FROM, TO, RoutingMode.FASTEST, vehicle=Vehicle.CAR)
    assert bc in _segments(route)

    await asyncio.sleep(2.2)
    board = await world.service.conditions()
    assert board.condition_at(bc, True, datetime.now(tz=UTC), Vehicle.CAR).passable
    assert (await world.client.get("/api/v1/road-updates/public")).json() == []
    route = await world.service.plan(FROM, TO, RoutingMode.FASTEST)
    assert _segments(route) == [ab, bc, cd]
    listed = await world.client.get("/api/v1/official/road-updates", headers=headers)
    assert listed.json()[0]["status"] == "ENDED"


@pytest.mark.asyncio
async def test_wrong_passwords_lock_the_account_and_logout_ends_the_session(
    world: World,
) -> None:
    username = await world.official(UserRole.MUNICIPAL_OPERATOR)
    for _ in range(settings.official_login_max_failures):
        assert (await world.login(username, "wrong password!")).status_code == 401
    locked = await world.login(username)
    assert locked.status_code == 401  # even the right password, while locked

    other = await world.login(await world.official(UserRole.MUNICIPAL_OPERATOR))
    headers = {"Authorization": f"Bearer {other.json()['token']}"}
    assert (await world.client.get("/api/v1/auth/official/me", headers=headers)).status_code == 200
    assert (
        await world.client.post("/api/v1/auth/official/logout", headers=headers)
    ).status_code == 204
    assert (await world.client.get("/api/v1/auth/official/me", headers=headers)).status_code == 401
