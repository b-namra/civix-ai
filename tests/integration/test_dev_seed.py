"""The development seed refuses anything that is not explicitly development."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import dev_seed
from app.domain.core_models import Municipality, User


@pytest.mark.parametrize("value", [None, "", "production", "Development", "staging"])
def test_refuses_outside_development(value: str | None, monkeypatch: pytest.MonkeyPatch) -> None:
    if value is None:
        monkeypatch.delenv("CIVIX_ENV", raising=False)
    else:
        monkeypatch.setenv("CIVIX_ENV", value)
    monkeypatch.setattr(dev_seed, "_run", lambda: pytest.fail("must not touch the database"))

    with pytest.raises(SystemExit, match="Refusing to seed"):
        dev_seed.main()


async def test_seeding_twice_creates_one_of_each(
    db_engine: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CIVIX_ENV", "development")
    # Rolled back, so the test leaves nothing behind.
    async with db_engine.connect() as connection:
        transaction = await connection.begin()
        async with AsyncSession(bind=connection, autoflush=False) as session:
            await dev_seed.seed(session)
            await dev_seed.seed(session)
            users = await session.scalar(
                select(func.count())
                .select_from(User)
                .where(User.municipality_id == dev_seed.MUNICIPALITY_ID)
            )
            assert users == 2
            assert await session.get(Municipality, dev_seed.MUNICIPALITY_ID) is not None
        await transaction.rollback()
