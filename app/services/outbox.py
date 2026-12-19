"""Claim and process ``observation.received`` rows from the transactional outbox.

Guarantees:

* **One worker per event.** The row is locked ``FOR UPDATE SKIP LOCKED`` for the
  whole transaction, so other workers skip it instead of waiting.
* **Safe to retry.** The incident changes and ``processed_at`` commit together.
  If a worker dies, the database rolls back and the event is still pending.
* **Failures are kept.** The work runs in a savepoint: a failure undoes it but
  records ``attempts``, ``last_error`` and the next ``available_at``.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.application.photo_analysis import PhotoAnalyser
from app.domain.core_models import DomainEvent
from app.services.report_pipeline import process_observation

logger = logging.getLogger(__name__)

HANDLED_EVENT = "observation.received"
MAX_ATTEMPTS = 8
RETRY_BASE_SECONDS = 5
RETRY_MAX_SECONDS = 3600


class EventOutcome(StrEnum):
    PROCESSED = "PROCESSED"
    FAILED = "FAILED"


def retry_delay(attempts: int) -> timedelta:
    return timedelta(seconds=min(RETRY_MAX_SECONDS, RETRY_BASE_SECONDS * 2 ** (attempts - 1)))


async def process_next_event(
    factory: async_sessionmaker[AsyncSession],
    *,
    event_id: uuid.UUID | None = None,
    analyser: PhotoAnalyser | None = None,
) -> EventOutcome | None:
    """Process one due event. ``None`` means there was nothing to claim."""
    async with factory() as session, session.begin():
        statement = (
            select(DomainEvent)
            .where(
                DomainEvent.event_type == HANDLED_EVENT,
                DomainEvent.processed_at.is_(None),
                DomainEvent.attempts < MAX_ATTEMPTS,
                DomainEvent.available_at <= datetime.now(UTC),
            )
            .order_by(DomainEvent.available_at, DomainEvent.occurred_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if event_id is not None:
            statement = statement.where(DomainEvent.id == event_id)
        event = (await session.execute(statement)).scalars().first()
        if event is None:
            return None

        claimed_id, aggregate_id, attempts = event.id, event.aggregate_id, event.attempts + 1
        try:
            async with session.begin_nested():
                await process_observation(session, aggregate_id, analyser=analyser)
        except Exception as exc:
            logger.exception("Event %s failed on attempt %s", claimed_id, attempts)
            event.last_error = f"{type(exc).__name__}: {exc}"[:2000]
            event.available_at = datetime.now(UTC) + retry_delay(attempts)
            outcome = EventOutcome.FAILED
        else:
            event.processed_at = datetime.now(UTC)
            event.last_error = None
            outcome = EventOutcome.PROCESSED
        event.attempts = attempts
        return outcome


__all__ = [
    "HANDLED_EVENT",
    "MAX_ATTEMPTS",
    "EventOutcome",
    "process_next_event",
    "retry_delay",
]
