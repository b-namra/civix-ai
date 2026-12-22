"""The alert job on the existing Celery app (``app.worker.celery_app``)."""

from __future__ import annotations

import asyncio
import contextlib

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.alerts.engine import Outcome, run
from app.alerts.live import build_hub
from app.alerts.planned import live_planner
from app.alerts.push import push_delivery
from app.infrastructure.config import settings
from app.worker import celery_app

celery_app.conf.beat_schedule["scan-alerts"] = {
    "task": "civix.scan_alerts",
    "schedule": settings.alerts_poll_seconds,
}


async def run_once() -> Outcome:
    # Each task has its own event loop, so neither connections nor Redis clients are reused.
    engine = create_async_engine(settings.effective_database_url, poolclass=NullPool)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    hub = build_hub()
    try:
        return await run(
            factory, push=push_delivery(factory), publish=hub.publish, planner=live_planner()
        )
    finally:
        if hub.client is not None:
            with contextlib.suppress(Exception):
                await hub.client.aclose()
        await engine.dispose()


@celery_app.task(name="civix.scan_alerts", ignore_result=True)  # type: ignore[untyped-decorator]
def scan_alerts() -> dict[str, int]:
    """Alert subscribers about roads that became blocked or closed, and heavy rain."""
    outcome = asyncio.run(run_once())
    return {k: v for k, v in vars(outcome).items() if isinstance(v, int)}


__all__ = ["celery_app", "run_once", "scan_alerts"]
