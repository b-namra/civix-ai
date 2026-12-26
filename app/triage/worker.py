"""The suggested-priority job on the existing Celery app (``app.worker.celery_app``)."""

from __future__ import annotations

import asyncio

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.infrastructure.config import settings
from app.triage.suggest import refresh_with
from app.worker import celery_app

celery_app.conf.beat_schedule["suggest-priority"] = {
    "task": "civix.suggest_priority",
    "schedule": settings.priority_suggest_poll_seconds,
}


async def run_once() -> int:
    # Each task has its own event loop, so connections must not be pooled.
    engine = create_async_engine(settings.effective_database_url, poolclass=NullPool)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    try:
        return await refresh_with(factory)
    finally:
        await engine.dispose()


@celery_app.task(name="civix.suggest_priority", ignore_result=True)  # type: ignore[untyped-decorator]
def suggest_priority() -> int:
    """Score new or changed open incidents: suggested severity and priority, by rules."""
    return asyncio.run(run_once())


__all__ = ["celery_app", "run_once", "suggest_priority"]
