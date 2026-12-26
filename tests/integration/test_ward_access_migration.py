"""Migration 0025 keeps every account's access and lists the ones it can't classify."""

from __future__ import annotations

import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select, update

from app.domain.core_models import AuditLog, StaffWard, User, Ward
from app.domain.enums import UserRole
from tests.integration.test_road_updates_api import World, world  # noqa: F401
from tests.integration.test_valley_placement import _load_valley

pytestmark = pytest.mark.asyncio

_PATH = Path(__file__).parents[2] / "alembic" / "versions" / "0025_ward_access.py"


def _migration() -> Any:
    spec = importlib.util.spec_from_file_location("ward_access_0025", _PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def _user(world: World, role: UserRole, municipality: str | None = "A") -> User:  # noqa: F811
    username = await world.official(role, municipality)
    async with world.factory() as db:
        return (
            await db.execute(select(User).where(User.external_subject == f"test:{username}"))
        ).scalar_one()


async def test_every_account_keeps_its_access_and_doubtful_ones_are_listed(
    world: World,  # noqa: F811
) -> None:
    await _load_valley(world)
    limited = await _user(world, UserRole.MUNICIPAL_OPERATOR)
    wards_gone = await _user(world, UserRole.MUNICIPAL_OPERATOR)
    whole = await _user(world, UserRole.MUNICIPAL_OPERATOR)
    cleared = await _user(world, UserRole.MUNICIPAL_OPERATOR)
    admin = await _user(world, UserRole.SYSTEM_ADMIN, None)
    elsewhere = await _user(world, UserRole.MUNICIPAL_OPERATOR, "B")
    now = datetime.now(UTC)
    async with world.factory() as db:
        ward = (await db.execute(select(Ward).where(Ward.code == "1"))).scalar_one()
        for user in (limited, admin, elsewhere):
            db.add(StaffWard(user_id=user.id, ward_id=ward.id))
        for user, codes, at in (
            (wards_gone, ["1"], now - timedelta(days=2)),
            (cleared, ["1"], now - timedelta(days=3)),
            (cleared, [], now - timedelta(days=1)),
        ):
            db.add(
                AuditLog(
                    action="admin.staff.edit",
                    resource_type="user",
                    resource_id=str(user.id),
                    new_value={"ward_codes": codes},
                    created_at=at,
                )
            )
        # as before the migration: nobody is marked
        await db.execute(update(User).values(ward_limited=False))
        await db.commit()

    async with world.factory() as db:
        rows = await db.run_sync(lambda s: _migration().classify(s.connection()))
        await db.commit()
        marked = {u.id: u.ward_limited for u in (await db.execute(select(User))).scalars().all()}
        logged = {
            (a.resource_id, (a.new_value or {}).get("reason"))
            for a in (
                await db.execute(
                    select(AuditLog).where(AuditLog.action == "migration.ward_access.review")
                )
            ).scalars()
        }

    # today's access is kept
    assert marked[limited.id] is True
    assert marked[elsewhere.id] is True
    assert marked[wards_gone.id] is False and marked[whole.id] is False
    assert marked[admin.id] is False and marked[cleared.id] is False
    # the ones in doubt are listed and logged, the clear ones are not
    listed = {(u, r) for u, r in rows}
    assert (wards_gone.id, "WARDS_REMOVED") in listed
    assert (admin.id, "ROLE_IGNORES_WARDS") in listed
    assert (elsewhere.id, "WARDS_IN_OTHER_MUNICIPALITY") in listed
    mine = {limited.id, whole.id, cleared.id}
    assert not {u for u, _ in rows} & mine
    assert (str(wards_gone.id), "WARDS_REMOVED") in logged
