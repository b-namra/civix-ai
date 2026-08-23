"""Lightweight scheduling abstraction for periodic ingestion jobs."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Coroutine
from contextlib import suppress
from datetime import UTC, datetime
from typing import Any

logger = logging.getLogger(__name__)


class IngestionScheduler:
    """Lightweight abstraction for periodic jobs.

    Designed so Redis/Celery can be introduced later without changing
    provider/domain contracts.
    """

    def __init__(self) -> None:
        self._jobs: dict[str, dict[str, Any]] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._running = False

    def register_job(
        self,
        name: str,
        coroutine_factory: Callable[[], Coroutine[Any, Any, None]],
        interval_seconds: int,
    ) -> None:
        if name in self._jobs:
            raise ValueError(f"Job '{name}' is already registered")
        if interval_seconds <= 0:
            raise ValueError("interval_seconds must be positive")
        self._jobs[name] = {
            "coroutine_factory": coroutine_factory,
            "interval_seconds": interval_seconds,
        }
        logger.debug("Registered job '%s' with interval %ds", name, interval_seconds)

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        for name, job in self._jobs.items():
            task = asyncio.create_task(self._run_job(name, job))
            self._tasks[name] = task
            logger.info("Started job '%s'", name)

    async def stop(self) -> None:
        self._running = False
        for name, task in self._tasks.items():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            logger.info("Stopped job '%s'", name)
        self._tasks.clear()

    async def _run_job(self, name: str, job: dict[str, Any]) -> None:
        coroutine_factory = job["coroutine_factory"]
        interval = job["interval_seconds"]
        while self._running:
            start = datetime.now(tz=UTC)
            try:
                await coroutine_factory()
            except Exception as exc:
                logger.error("Job '%s' failed: %s", name, exc)
            elapsed = (datetime.now(tz=UTC) - start).total_seconds()
            sleep_time = max(0, interval - elapsed)
            try:
                await asyncio.sleep(sleep_time)
            except asyncio.CancelledError:
                break

    @property
    def is_running(self) -> bool:
        return self._running


__all__ = ["IngestionScheduler"]
