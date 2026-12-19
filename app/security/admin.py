"""The admin path for official accounts: a server-side command, not an HTTP route.

Official (municipal staff) accounts are created only here, by someone who can run
commands on the server with its database credentials. No HTTP route creates one:
``POST /auth/register`` only ever makes a CITIZEN, and the ``/auth/official/*``
paths are sign-in aliases with no sign-up.

    uv run python -m app.security.admin --username ktm-operator \\
        --role MUNICIPAL_OPERATOR --municipality-code KMC

The password is read from the terminal (or ``--password-stdin``), never from an
argument, so it doesn't end up in shell history.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import sys
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.core_models import Municipality, User
from app.domain.enums import UserRole
from app.domain.models import OfficialCredential
from app.security.passwords import hash_password
from app.security.sessions import OFFICIAL_ROLES, UsernameTaken, normalize_username


async def create_official(
    db: AsyncSession,
    *,
    username: str,
    password: str,
    role: UserRole,
    municipality_code: str | None,
    display_name: str | None = None,
) -> uuid.UUID:
    """Create a staff account. Refuses CITIZEN (citizens sign up themselves)."""
    if role not in OFFICIAL_ROLES:
        raise ValueError("Use /auth/register for citizens; this makes staff accounts only.")
    name = normalize_username(username)
    municipality = None
    if municipality_code is not None:
        municipality = (
            (await db.execute(select(Municipality).where(Municipality.code == municipality_code)))
            .scalars()
            .first()
        )
        if municipality is None:
            raise ValueError("Unknown municipality")
    elif role is not UserRole.SYSTEM_ADMIN:
        raise ValueError("Municipal staff need a municipality")
    password_hash = hash_password(password)
    if (
        await db.execute(select(OfficialCredential).where(OfficialCredential.username == name))
    ).first():
        raise UsernameTaken(name)
    user = User(
        id=uuid.uuid4(),
        external_subject=f"official:{name}",
        municipality_id=municipality.id if municipality else None,
        role=role,
        display_name=display_name,
        is_active=True,
    )
    db.add(user)
    await db.flush()
    db.add(
        OfficialCredential(
            user_id=user.id,
            username=name,
            password_hash=password_hash,
            failed_attempts=0,
            password_changed_at=datetime.now(tz=UTC) - timedelta(seconds=1),
        )
    )
    await db.commit()
    return user.id


def main(argv: list[str] | None = None) -> int:
    from app.infrastructure.database import dispose_engine, get_session_factory

    staff = sorted(role.value for role in OFFICIAL_ROLES)
    parser = argparse.ArgumentParser(description="Create an official (staff) account.")
    parser.add_argument("--username", required=True)
    parser.add_argument("--role", required=True, choices=staff)
    parser.add_argument("--municipality-code")
    parser.add_argument("--display-name")
    parser.add_argument("--password-stdin", action="store_true")
    args = parser.parse_args(argv)
    password = (
        sys.stdin.readline().rstrip("\n") if args.password_stdin else getpass.getpass("Password: ")
    )

    async def run() -> uuid.UUID:
        try:
            async with get_session_factory()() as db:
                return await create_official(
                    db,
                    username=args.username,
                    password=password,
                    role=UserRole(args.role),
                    municipality_code=args.municipality_code,
                    display_name=args.display_name,
                )
        finally:
            await dispose_engine()

    try:
        asyncio.run(run())
    except (ValueError, UsernameTaken) as exc:
        print(f"Not created: {exc}", file=sys.stderr)
        return 1
    print(f"Created {args.role} {normalize_username(args.username)!r}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
