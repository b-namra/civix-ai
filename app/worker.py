"""Celery worker configuration for durable Civix background workflows."""

from __future__ import annotations

import asyncio
import uuid

from celery import Celery
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.infrastructure.config import settings
from app.services.outbox import process_next_event

#: How often the beat scheduler checks the outbox for pending reports.
OUTBOX_POLL_SECONDS = 5.0
OUTBOX_BATCH_SIZE = 50

celery_app = Celery("civix", broker=settings.redis_url, backend=settings.redis_url)
celery_app.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    beat_schedule={
        "process-outbox": {"task": "civix.process_outbox", "schedule": OUTBOX_POLL_SECONDS},
    },
)


async def drain_outbox(
    event_id: uuid.UUID | None = None, *, limit: int = OUTBOX_BATCH_SIZE
) -> list[str]:
    """Process due events one transaction at a time and return their outcomes."""
    # Each task has its own event loop, so connections must not be pooled.
    engine = create_async_engine(settings.effective_database_url, poolclass=NullPool)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    outcomes: list[str] = []
    try:
        while len(outcomes) < limit:
            outcome = await process_next_event(factory, event_id=event_id)
            if outcome is None:
                break
            outcomes.append(outcome.value)
    finally:
        await engine.dispose()
    return outcomes


@celery_app.task(name="civix.process_outbox", ignore_result=True)  # type: ignore[untyped-decorator]
def process_outbox() -> list[str]:
    """Periodic poll: the outbox, not the broker, is the record of pending work."""
    return asyncio.run(drain_outbox())


@celery_app.task(  # type: ignore[untyped-decorator]
    name="civix.dispatch_domain_event",
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_jitter=True,
    max_retries=7,
)
def dispatch_domain_event(event_id: str) -> dict[str, str]:
    """Process one named event now, if it is still pending and unclaimed."""
    outcomes = asyncio.run(drain_outbox(uuid.UUID(event_id), limit=1))
    return {"event_id": event_id, "state": outcomes[0] if outcomes else "SKIPPED"}


__all__ = ["celery_app", "dispatch_domain_event", "drain_outbox", "process_outbox"]
