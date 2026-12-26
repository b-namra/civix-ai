"""Development-only demo data: one municipality, one citizen, one official.

Run with ``CIVIX_ENV=development python -m app.dev_seed``. It refuses unless
``CIVIX_ENV`` is exactly ``development``, so an unset or production environment
is never seeded. Running it again changes nothing.
"""

from __future__ import annotations

import asyncio
import os
import sys
import uuid
from collections.abc import Mapping

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.core_models import Municipality, User
from app.domain.enums import UserRole
from app.infrastructure.database import dispose_engine, get_session_factory

MUNICIPALITY_ID = uuid.UUID("11111111-1111-1111-1111-111111111111")
CITIZEN_ID = uuid.UUID("22222222-2222-2222-2222-222222222222")
OFFICIAL_ID = uuid.UUID("33333333-3333-3333-3333-333333333333")

_USERS = (
    (CITIZEN_ID, "dev-citizen", UserRole.CITIZEN),
    (OFFICIAL_ID, "dev-official", UserRole.MUNICIPAL_SUPERVISOR),
)


def require_development(environment: Mapping[str, str]) -> None:
    value = environment.get("CIVIX_ENV")
    if value != "development":
        raise SystemExit(
            f"Refusing to seed: CIVIX_ENV is {value!r}, and only 'development' is allowed."
        )


async def seed(session: AsyncSession) -> None:
    """Add whatever is missing. The caller commits."""
    require_development(os.environ)
    if await session.get(Municipality, MUNICIPALITY_ID) is None:
        session.add(Municipality(id=MUNICIPALITY_ID, code="dev", name="Development Municipality"))
        await session.flush()
    for user_id, subject, role in _USERS:
        if await session.get(User, user_id) is None:
            session.add(
                User(
                    id=user_id,
                    external_subject=subject,
                    municipality_id=MUNICIPALITY_ID,
                    role=role,
                )
            )
    await session.flush()


async def _run() -> None:
    try:
        async with get_session_factory()() as session, session.begin():
            await seed(session)
    finally:
        await dispose_engine()


def main() -> None:
    require_development(os.environ)
    asyncio.run(_run())
    sys.stdout.write(
        f"municipality {MUNICIPALITY_ID}\ncitizen      {CITIZEN_ID}  CITIZEN\n"
        f"official     {OFFICIAL_ID}  MUNICIPAL_SUPERVISOR\n"
    )


if __name__ == "__main__":
    main()
