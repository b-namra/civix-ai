"""Seed a fresh deployment: municipalities with their offices, and optional demo accounts.

    python scripts/seed_deploy.py                 # municipalities and offices only
    python scripts/seed_deploy.py --demo-accounts  # also demo staff and a demo citizen
    python scripts/seed_deploy.py --demo-data      # also synthetic demo incidents and roads
    python scripts/seed_deploy.py --remove-demo-data

Running it again changes nothing that already exists. Staff accounts are made with
the admin command's own function (``app.security.admin.create_official``), the only
way official accounts are created; the demo citizen goes through citizen sign-up.
Demo passwords are generated, printed once on this terminal, and never stored in
plain text. Change or remove the demo accounts before real use.

``--demo-data`` adds synthetic incidents across the valley in all six report
categories and a few roads that demo reporters say are blocked
(``app/demo_data.py``). Every row is marked "demo (synthetic)". Run it again shortly
before a demo to make the times recent. ``--remove-demo-data`` deletes the demo
incidents; the demo road reports can't be deleted (append-only) and fade within 6 h.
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

from app import demo_data  # noqa: E402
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


async def _live_roads() -> tuple[Any, Any] | None:
    """The live road network and evidence board, or None if no map is imported."""
    from app.routing.network import RoutingError
    from app.routing.service import build_live_service

    service = build_live_service()
    try:
        return await service.network(), service.evidence_board
    except RoutingError as exc:
        print(f"no road reports: {exc}")
        return None


async def seed_demo_data(factory: Any) -> None:
    from datetime import UTC, datetime

    now = datetime.now(UTC)
    async with factory() as db:
        added, refreshed = await demo_data.seed_incidents(db, now)
    print(
        f"demo incidents: {added} added, {refreshed} moved to recent times ({demo_data.DEMO_LABEL})"
    )
    async with factory() as db:
        await demo_data.seed_reporters(db, now)
    roads = await _live_roads()
    if roads is None:
        return
    network, board = roads
    for place, stretch, status in await demo_data.seed_road_reports(board, network, now):
        print(f"demo road report near {place}: {stretch} is now {status}")
    print("Road reports fade within a few hours: run this again shortly before the demo.")


async def remove_demo_data(factory: Any) -> None:
    async with factory() as db:
        counts, stretches = await demo_data.remove(db)
    print("removed " + ", ".join(f"{n} {kind}" for kind, n in counts.items()))
    roads = await _live_roads() if stretches else None
    if roads is not None:
        _, board = roads
        for stretch in stretches:
            verdict = await board.assess(stretch)
            print(f"{stretch} is now {verdict.status.value}")


async def run(demo_accounts: bool, demo: bool = False, remove_demo: bool = False) -> None:
    factory = get_session_factory()
    try:
        async with factory() as db:
            for line in await seed_municipalities(db) or ["municipalities already seeded"]:
                print(line)
        if remove_demo:
            await remove_demo_data(factory)
        elif demo:
            await seed_demo_data(factory)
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
    parser.add_argument(
        "--demo-data",
        action="store_true",
        help="add synthetic demo incidents and road reports, marked 'demo (synthetic)'",
    )
    parser.add_argument(
        "--remove-demo-data", action="store_true", help="delete everything --demo-data made"
    )
    args = parser.parse_args()
    asyncio.run(run(args.demo_accounts, args.demo_data, args.remove_demo_data))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
