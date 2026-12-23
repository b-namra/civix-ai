"""Loading boundaries matches the seeded municipality, places the ward, and lists both."""

from __future__ import annotations

import gzip
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.boundaries.loader import load, read
from app.domain.core_models import Municipality, Ward
from app.infrastructure.database import get_db
from tests.unit.test_boundaries import OSM

pytestmark = pytest.mark.asyncio


async def test_load_then_list(db_engine: Any, tmp_path: Path) -> None:
    from app.api.main import app

    path = tmp_path / "admin.osm.gz"
    path.write_bytes(gzip.compress(OSM.encode()))
    areas = read(path)
    async with db_engine.connect() as connection:
        outer = await connection.begin()
        factory = async_sessionmaker(
            bind=connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
        )
        try:
            async with factory() as db:
                existing = (
                    await db.execute(select(Municipality).where(Municipality.code == "KMC"))
                ).scalar_one_or_none()
                if existing is None:
                    db.add(
                        Municipality(
                            id=uuid.uuid4(), code="KMC", name="Kathmandu Metropolitan City"
                        )
                    )
                    await db.commit()
            async with factory() as db:
                result = await load(db, areas, source_version="admin.osm.gz")
                await db.commit()
            assert result.municipalities_updated == ["KMC"] and result.wards_added == 1
            async with factory() as db:  # a second run replaces, adds nothing
                again = await load(db, areas, source_version="admin.osm.gz")
                await db.commit()
            assert again.wards_added == 0 and again.wards_updated == 1
            async with factory() as db:
                ward = (
                    await db.execute(select(Ward).where(Ward.name == "Kathmandu-05"))
                ).scalar_one()
                assert ward.code == "5"

            async def _db() -> Any:
                async with factory() as session:
                    yield session

            app.dependency_overrides[get_db] = _db
            try:
                transport = httpx.ASGITransport(app=app)
                async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
                    listed = (await client.get("/api/v1/municipalities")).json()
            finally:
                app.dependency_overrides.pop(get_db, None)
            kmc = next(m for m in listed if m["code"] == "KMC")
            assert kmc["boundary_loaded"] is True and kmc["wards"] >= 1
            assert all(not m["code"].startswith("test-") for m in listed)
        finally:
            await outer.rollback()
