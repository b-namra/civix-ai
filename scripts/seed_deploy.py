"""Seed a fresh deployment: municipalities with their offices, and optional demo accounts.

    python scripts/seed_deploy.py                 # municipalities and offices only
    python scripts/seed_deploy.py --demo-accounts  # also demo staff and a demo citizen

Running it again changes nothing that already exists. Staff accounts are made with
the admin command's own function (``app.security.admin.create_official``), the only
way official accounts are created; the demo citizen goes through citizen sign-up.
Demo passwords are generated, printed once on this terminal, and never stored in
plain text. Change or remove the demo accounts before real use.
"""

from __future__ import annotations

import argparse
import asyncio
import secrets
import sys
import uuid
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select  # noqa: E402

from app.domain.core_models import Municipality  # noqa: E402
from app.domain.enums import UserRole  # noqa: E402
from app.infrastructure.database import dispose_engine, get_session_factory  # noqa: E402
from app.security.admin import create_official  # noqa: E402
from app.security.sessions import UsernameTaken, register_citizen  # noqa: E402

#: The valley's three metropolitan cities and their offices. Office names follow the
#: shape of ``Municipality.configuration["responsible_offices"]`` (app/application/offices.py).
MUNICIPALITIES: list[dict[str, Any]] = [
    {
        "code": "KMC",
        "name": "Kathmandu Metropolitan City",
        "offices": {
            "MUNICIPALITY": {
                "name_en": "Kathmandu Metropolitan City Office",
                "name_ne": "काठमाडौं महानगरपालिका कार्यालय",
            },
            "WARD_OFFICE": {"name_en": "Ward Office, Kathmandu", "name_ne": "वडा कार्यालय, काठमाडौं"},
        },
    },
    {
        "code": "LMC",
        "name": "Lalitpur Metropolitan City",
        "offices": {
            "MUNICIPALITY": {
                "name_en": "Lalitpur Metropolitan City Office",
                "name_ne": "ललितपुर महानगरपालिका कार्यालय",
            },
            "WARD_OFFICE": {"name_en": "Ward Office, Lalitpur", "name_ne": "वडा कार्यालय, ललितपुर"},
        },
    },
    {
        "code": "BMC",
        "name": "Bhaktapur Municipality",
        "offices": {
            "MUNICIPALITY": {
                "name_en": "Bhaktapur Municipality Office",
                "name_ne": "भक्तपुर नगरपालिका कार्यालय",
            },
            "WARD_OFFICE": {"name_en": "Ward Office, Bhaktapur", "name_ne": "वडा कार्यालय, भक्तपुर"},
        },
    },
]

DEMO_STAFF = [
    ("demo-operator", UserRole.MUNICIPAL_OPERATOR, "KMC", "Demo operator"),
    ("demo-supervisor", UserRole.MUNICIPAL_SUPERVISOR, "KMC", "Demo supervisor"),
]
DEMO_CITIZEN = ("demo-citizen", "KMC")


async def seed_municipalities(db: Any) -> list[str]:
    """Add missing municipalities and fill in offices they don't configure yet."""
    changed = []
    for spec in MUNICIPALITIES:
        row = (
            (await db.execute(select(Municipality).where(Municipality.code == spec["code"])))
            .scalars()
            .first()
        )
        if row is None:
            row = Municipality(id=uuid.uuid4(), code=spec["code"], name=spec["name"])
            row.configuration = {}
            db.add(row)
            changed.append(f"added {spec['code']}")
        configuration = dict(row.configuration or {})
        offices = dict(configuration.get("responsible_offices", {}))
        named = dict(offices.get("offices", {}))
        missing = {k: v for k, v in spec["offices"].items() if k not in named}
        if missing:
            offices["offices"] = named | missing
            configuration["responsible_offices"] = offices
            row.configuration = configuration
            changed.append(f"offices for {spec['code']}: {', '.join(sorted(missing))}")
    await db.commit()
    return changed


async def seed_demo_accounts(factory: Any) -> list[tuple[str, str, str]]:
    made = []
    for username, role, code, name in DEMO_STAFF:
        password = secrets.token_urlsafe(18)
        async with factory() as db:
            try:
                await create_official(
                    db,
                    username=username,
                    password=password,
                    role=role,
                    municipality_code=code,
                    display_name=name,
                )
            except UsernameTaken:
                continue
        made.append((username, role.value, password))
    username, code = DEMO_CITIZEN
    password = secrets.token_urlsafe(18)
    async with factory() as db:
        try:
            await register_citizen(db, username=username, password=password, municipality_code=code)
            await db.commit()
            made.append((username, UserRole.CITIZEN.value, password))
        except UsernameTaken:
            await db.rollback()
    return made


async def run(demo_accounts: bool) -> None:
    factory = get_session_factory()
    try:
        async with factory() as db:
            for line in await seed_municipalities(db) or ["municipalities already seeded"]:
                print(line)
        if demo_accounts:
            made = await seed_demo_accounts(factory)
            if not made:
                print("demo accounts already exist (passwords unchanged)")
            for username, role, password in made:
                print(f"created {role} {username!r} with password {password}")
            if made:
                print("Write these down now: they are not shown again.")
    finally:
        await dispose_engine()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--demo-accounts", action="store_true")
    args = parser.parse_args()
    asyncio.run(run(args.demo_accounts))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
