"""Create a test official account. DEVELOPMENT ONLY.

There is no public sign-up for officials. On a laptop, this script makes one
municipality (if needed), one municipal user and a password login for it, so
the official screens can be tried. It refuses to run unless
``ALLOW_DEV_OFFICIALS=true`` is set, and that must never be set on a real
deployment.

    ALLOW_DEV_OFFICIALS=true uv run python scripts/create_dev_official.py \\
        --username ktm-operator --municipality-code KMC

The password is read from the terminal (or ``--password-stdin``), never from a
command-line argument, so it doesn't end up in shell history.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import sys
import uuid

from sqlalchemy import select

from app.domain.core_models import Municipality, User
from app.domain.enums import UserRole
from app.domain.models import AccountCredential
from app.infrastructure.config import settings
from app.infrastructure.database import get_session_factory
from app.security.passwords import MIN_PASSWORD_LENGTH, hash_password
from app.security.sessions import normalize_username

ROLES = {
    "operator": UserRole.MUNICIPAL_OPERATOR,
    "supervisor": UserRole.MUNICIPAL_SUPERVISOR,
    "viewer": UserRole.MUNICIPAL_VIEWER,
    "citizen": UserRole.CITIZEN,  # citizens can also sign up with POST /auth/register
}


async def create(args: argparse.Namespace, password: str) -> None:
    async with get_session_factory()() as db:
        municipality = (
            await db.execute(
                select(Municipality).where(Municipality.code == args.municipality_code)
            )
        ).scalar_one_or_none()
        if municipality is None:
            municipality = Municipality(
                id=uuid.uuid4(),
                code=args.municipality_code,
                name=args.municipality_name or args.municipality_code,
                configuration={"created_by": "scripts/create_dev_official.py (development)"},
            )
            db.add(municipality)
            await db.flush()
        username = normalize_username(args.username)
        existing = (
            await db.execute(
                select(AccountCredential).where(AccountCredential.username == username)
            )
        ).scalar_one_or_none()
        if existing is not None:
            sys.exit(f"Username {username!r} already exists.")
        user = User(
            id=uuid.uuid4(),
            external_subject=f"dev:{username}",
            municipality_id=municipality.id,
            role=ROLES[args.role],
            display_name=args.display_name or username,
            is_active=True,
        )
        db.add(user)
        await db.flush()
        db.add(
            AccountCredential(
                user_id=user.id, username=username, password_hash=hash_password(password)
            )
        )
        await db.commit()
    print(
        f"Created {args.role} {username!r} for {municipality.name} ({municipality.code}). "
        "Sign in at /official."
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--username", required=True)
    parser.add_argument("--display-name")
    parser.add_argument("--role", choices=sorted(ROLES), default="operator")
    parser.add_argument("--municipality-code", default="KMC")
    parser.add_argument("--municipality-name", default="Kathmandu Metropolitan City")
    parser.add_argument("--password-stdin", action="store_true")
    args = parser.parse_args()
    if not settings.allow_dev_officials:
        sys.exit(
            "Refusing: this creates test logins. Set ALLOW_DEV_OFFICIALS=true on a laptop only."
        )
    if args.password_stdin:
        password = sys.stdin.readline().rstrip("\n")
    else:
        password = getpass.getpass("Password for the test official: ")
        if getpass.getpass("Again: ") != password:
            sys.exit("The passwords don't match.")
    if len(password) < MIN_PASSWORD_LENGTH:
        sys.exit(f"Use at least {MIN_PASSWORD_LENGTH} characters.")
    asyncio.run(create(args, password))


if __name__ == "__main__":
    main()
