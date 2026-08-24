"""Database infrastructure for the Civix platform.

Provides the async SQLAlchemy engine, session factory, the FastAPI ``get_db``
dependency and an ``init_db`` helper used by tooling and tests. The engine is
created lazily from :class:`app.infrastructure.config.Settings` and never holds
global mutable ORM state beyond the engine/sessionmaker singletons, which are
acceptable infrastructure-level resources (not domain state).
"""

from __future__ import annotations

from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.domain import (
    core_models,  # noqa: F401  (ensures metadata registration)
    gis_models,  # noqa: F401  (ensures metadata registration)
    models,  # noqa: F401  (ensures metadata registration)
)
from app.infrastructure.config import settings

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def get_engine() -> AsyncEngine:
    """Return the process-wide async engine, creating it on first use."""
    global _engine
    if _engine is None:
        _engine = create_async_engine(
            settings.effective_database_url,
            echo=False,
            pool_pre_ping=True,
            future=True,
        )
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Return the process-wide async session factory."""
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(
            bind=get_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
    return _session_factory


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency that yields an :class:`AsyncSession`."""
    factory = get_session_factory()
    async with factory() as session:
        yield session


async def init_db(base: type[DeclarativeBase] | None = None) -> None:
    """Create all tables declared on ``base.metadata`` (or the domain ``Base``).

    Note: in production schema management is performed by Alembic. This helper
    exists for local bootstrapping and test fixtures.
    """
    from app.domain.base import Base

    target = base or Base
    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(target.metadata.create_all)


async def dispose_engine() -> None:
    """Dispose the engine and reset cached infrastructure (used by tests)."""
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _session_factory = None
