"""Celery worker configuration for durable Civix background workflows."""

from __future__ import annotations

from celery import Celery

from app.infrastructure.config import settings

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
)


@celery_app.task(  # type: ignore[untyped-decorator]
    name="civix.dispatch_domain_event",
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_jitter=True,
    max_retries=7,
)
def dispatch_domain_event(event_id: str) -> dict[str, str]:
    """Worker entrypoint; event-specific handlers claim the outbox row idempotently."""
    return {"event_id": event_id, "state": "ACCEPTED"}


__all__ = ["celery_app", "dispatch_domain_event"]
