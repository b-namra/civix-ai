# ruff: noqa: F811  (the `world` fixture is imported from the road-update tests)
"""A citizen token reaches no official endpoint, and no HTTP route can make an official.

The list of official endpoints is not written by hand: it is read from the app's
routes, so a new staff route is covered the day it is added.
"""

from __future__ import annotations

import re
import uuid
from pathlib import Path
from typing import Any

import pytest
from fastapi.routing import APIRoute
from sqlalchemy import select

from app.domain.core_models import User
from app.domain.enums import UserRole
from app.security.admin import create_official
from app.security.rbac import ROLE_PERMISSIONS
from app.security.sessions import get_official
from tests.integration.test_road_updates_api import PASSWORD, World, world  # noqa: F401

pytestmark = pytest.mark.asyncio


def _calls(dependant: Any) -> list[Any]:
    found = []
    for sub in dependant.dependencies:
        found.append(sub.call)
        found.extend(_calls(sub))
    return found


def _staff_only(call: Any) -> bool:
    """Is this dependency one that a citizen can never pass?"""
    if call is get_official or getattr(call, "staff_only", False):
        return True
    name = getattr(call, "__qualname__", "")
    if name.startswith("require_official.<locals>"):
        return True
    if name.startswith("require_permission.<locals>"):
        cells = [c.cell_contents for c in (call.__closure__ or ())]
        return not any(p in ROLE_PERMISSIONS[UserRole.CITIZEN] for p in cells)
    return False


def all_routes() -> list[tuple[str, set[str], Any]]:
    """(path, methods, dependant) for every API route, with included routers flattened."""
    from app.api.main import app

    found: list[tuple[str, set[str], Any]] = []
    for route in app.routes:
        if isinstance(route, APIRoute):
            found.append((route.path, set(route.methods), route.dependant))
        elif hasattr(route, "effective_route_contexts"):  # FastAPI's lazy included routers
            for context in route.effective_route_contexts():
                if context.dependant is not None and context.methods:
                    found.append((context.path, set(context.methods), context.dependant))
    return found


def official_routes() -> list[tuple[str, str]]:
    routes = []
    for path, methods, dependant in all_routes():
        if any(_staff_only(c) for c in _calls(dependant)):
            for method in sorted(methods - {"HEAD", "OPTIONS"}):
                routes.append((method, path))
    return routes


def _fill(path: str) -> str:
    return re.sub(r"\{[^}]+\}", str(uuid.uuid4()), path)


async def test_a_citizen_token_is_refused_by_every_official_endpoint(world: World) -> None:
    routes = official_routes()
    paths = {path for _, path in routes}
    # The detection must at least find every /official route and the incident queue.
    # (/auth/official/* are the sign-in aliases, open to every role.)
    declared = {
        path
        for path, _, _ in all_routes()
        if "/official/" in path and not path.startswith("/api/v1/auth/")
    }
    assert declared and declared <= paths
    assert "/api/v1/incidents" in paths
    assert len(routes) >= 10

    citizen = await world.token(UserRole.CITIZEN)
    allowed = []
    for method, path in routes:
        response = await world.client.request(method, _fill(path), headers=citizen, json={})
        if response.status_code != 403:
            allowed.append((method, path, response.status_code))
    assert allowed == [], allowed

    # The same holds with no token at all (401), and staff do get through the door.
    for method, path in routes[:5]:
        response = await world.client.request(method, _fill(path), json={})
        assert response.status_code == 401, (method, path)
    staff = await world.token(UserRole.MUNICIPAL_OPERATOR)
    assert (
        await world.client.get("/api/v1/official/road-updates", headers=staff)
    ).status_code == 200


async def test_no_http_route_creates_an_official(world: World) -> None:
    # The only sign-up route is /auth/register; the /auth/official/* aliases have none.
    signups = sorted(
        path
        for path, methods, _ in all_routes()
        if "POST" in methods and re.search(r"register|sign-?up|account|users|officials?$", path)
    )
    assert signups == ["/api/v1/auth/register"]
    for path in ("/api/v1/auth/official/register", "/api/v1/auth/official/signup"):
        response = await world.client.post(path, json={"username": "x", "password": "y" * 12})
        assert response.status_code in {404, 405}, path

    code = await world.municipality("A")
    async with world.factory() as db:
        from app.domain.core_models import Municipality

        municipality = await db.get(Municipality, code)
        assert municipality is not None
        mcode = municipality.code
    body = {"password": "a long enough password", "municipality_code": mcode}
    for extra in ({"role": "SYSTEM_ADMIN"}, {"role": "MUNICIPAL_OPERATOR"}, {"is_staff": True}):
        response = await world.client.post(
            "/api/v1/auth/register", json={**body, "username": f"u{uuid.uuid4().hex[:8]}", **extra}
        )
        assert response.status_code == 422, extra
    name = f"c{uuid.uuid4().hex[:8]}"
    made = await world.client.post("/api/v1/auth/register", json={**body, "username": name})
    assert made.status_code == 201 and made.json()["official"]["role"] == "CITIZEN"
    # Signing in through the old official alias does not make a citizen staff.
    alias = await world.client.post(
        "/api/v1/auth/official/login", json={"username": name, "password": body["password"]}
    )
    assert alias.status_code == 200 and alias.json()["official"]["role"] == "CITIZEN"
    token = {"Authorization": f"Bearer {alias.json()['token']}"}
    assert (
        await world.client.get("/api/v1/official/road-updates", headers=token)
    ).status_code == 403


async def test_staff_accounts_come_only_from_the_admin_command(world: World) -> None:
    code = await world.municipality("A")
    async with world.factory() as db:
        from app.domain.core_models import Municipality

        municipality = await db.get(Municipality, code)
        assert municipality is not None
        with pytest.raises(ValueError):
            await create_official(
                db,
                username="not-a-citizen",
                password=PASSWORD,
                role=UserRole.CITIZEN,
                municipality_code=municipality.code,
            )
        name = f"op{uuid.uuid4().hex[:8]}"
        user_id = await create_official(
            db,
            username=name,
            password=PASSWORD,
            role=UserRole.MUNICIPAL_OPERATOR,
            municipality_code=municipality.code,
        )
        user = (await db.execute(select(User).where(User.id == user_id))).scalar_one()
        assert user.role is UserRole.MUNICIPAL_OPERATOR
    signed_in = await world.login(name)
    assert signed_in.status_code == 200
    assert signed_in.json()["official"]["role"] == "MUNICIPAL_OPERATOR"

    # In the app's own code, a staff credential is made in exactly two places: the
    # citizen sign-up (role fixed to CITIZEN) and the admin command.
    makers = sorted(
        str(p)
        for p in Path("app").rglob("*.py")
        if "OfficialCredential(" in p.read_text(encoding="utf-8")
    )
    assert makers == ["app/domain/models.py", "app/security/admin.py", "app/security/sessions.py"]
    sessions = Path("app/security/sessions.py").read_text(encoding="utf-8")
    assert "role=UserRole.CITIZEN" in sessions and "role=role" not in sessions
