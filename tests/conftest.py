"""Shared pytest fixtures for the Civix test suite.

Integration tests depend on a live PostGIS database. When ``DATABASE_URL`` is
not configured (or the database is unreachable) the integration fixtures skip
gracefully so that the suite still passes in environments without PostGIS.

Unit tests never touch the database.
"""

from __future__ import annotations

import os

# Unit tests have no Redis; the Redis trip store has its own tests.
os.environ.setdefault("TRIP_STORE", "memory")
os.environ.setdefault("RATE_LIMIT_STORE", "memory")
from collections.abc import AsyncGenerator
from uuid import UUID

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.domain import models  # noqa: F401
from app.domain.enums import UserRole
from app.infrastructure.database import get_db
from app.security.auth import get_principal
from app.security.rbac import Principal

DATABASE_URL = os.environ.get("DATABASE_URL")


def _require_db_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        pytest.skip("DATABASE_URL is not set; skipping database-backed test")
    return url


@pytest_asyncio.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    """Yield an async session bound to the configured PostGIS database.

    Assumes the Phase 0A schema already exists (run ``alembic upgrade head``).
    Tables are NOT dropped between tests, but the session is closed afterwards.
    """
    url = _require_db_url()
    engine = create_async_engine(url, poolclass=NullPool, future=True)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    async with factory() as session:
        yield session
    await engine.dispose()


@pytest_asyncio.fixture
async def db_engine() -> AsyncGenerator[object, None]:
    """Yield an async engine bound to the configured PostGIS database."""
    url = _require_db_url()
    engine = create_async_engine(url, poolclass=NullPool, future=True)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def api_client(
    db_session: AsyncSession,
) -> AsyncGenerator[object, None]:
    """Provide an httpx AsyncClient wired to the FastAPI app.

    The ``get_db`` dependency is overridden to reuse the test session, so data
    seeded by a test is immediately visible to the API under test.
    """
    import httpx

    from app.api.main import app

    async def _override_get_db() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_principal] = lambda: Principal(
        user_id=UUID("00000000-0000-0000-0000-000000000001"),
        role=UserRole.SYSTEM_ADMIN,
        municipality_id=None,
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def _fresh_report_limiter() -> None:
    """Each test starts with empty report counters (the limiter is a process singleton)."""
    from app.roadevidence.reporting import _default_limiter

    _default_limiter.cache_clear()
