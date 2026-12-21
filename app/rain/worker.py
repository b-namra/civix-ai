"""The rain-ingest job, on the existing Celery app.

This module adds one task and one beat entry to ``app.worker.celery_app``
without changing that file. Run the worker with
``celery -A app.celery_entry.celery_app worker --beat`` (as docker-compose.yml does)
so both the outbox job and this one are scheduled.
"""

from __future__ import annotations

import asyncio

import httpx
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.infrastructure.config import settings
from app.rain.ingest import ingest
from app.worker import celery_app

celery_app.conf.beat_schedule["ingest-rain"] = {
    "task": "civix.ingest_rain",
    "schedule": settings.rain_ingest_minutes * 60,
}


async def run_ingest() -> bool:
    # Each task has its own event loop, so connections must not be pooled.
    engine = create_async_engine(settings.effective_database_url, poolclass=NullPool)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    try:
        async with httpx.AsyncClient() as client:
            return await ingest(factory, client)
    finally:
        await engine.dispose()


@celery_app.task(name="civix.ingest_rain", ignore_result=True)  # type: ignore[untyped-decorator]
def ingest_rain() -> bool:
    """Fetch recent rain for the valley grid; on failure the feed flag goes down."""
    return asyncio.run(run_ingest())


__all__ = ["celery_app", "ingest_rain", "run_ingest"]
