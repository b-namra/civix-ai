"""Unit tests for the ingestion scheduler."""

from __future__ import annotations

import asyncio

import pytest

from app.services.scheduler import IngestionScheduler


async def test_job_registration() -> None:
    scheduler = IngestionScheduler()

    async def dummy_job() -> None:
        pass

    scheduler.register_job("test-job", dummy_job, 60)
    assert "test-job" in scheduler._jobs
    assert scheduler._jobs["test-job"]["interval_seconds"] == 60


async def test_job_registration_duplicate_raises() -> None:
    scheduler = IngestionScheduler()

    async def dummy_job() -> None:
        pass

    scheduler.register_job("test-job", dummy_job, 60)
    with pytest.raises(ValueError, match="already registered"):
        scheduler.register_job("test-job", dummy_job, 60)


async def test_job_registration_invalid_interval_raises() -> None:
    scheduler = IngestionScheduler()

    async def dummy_job() -> None:
        pass

    with pytest.raises(ValueError, match="positive"):
        scheduler.register_job("test-job", dummy_job, 0)


async def test_scheduler_start_stop() -> None:
    scheduler = IngestionScheduler()
    call_count = 0

    async def counting_job() -> None:
        nonlocal call_count
        call_count += 1

    scheduler.register_job("counting", counting_job, 1)

    await scheduler.start()
    assert scheduler.is_running is True
    await asyncio.sleep(0.1)
    await scheduler.stop()
    assert scheduler.is_running is False
    assert call_count >= 1


async def test_scheduler_double_start_is_idempotent() -> None:
    scheduler = IngestionScheduler()

    async def dummy_job() -> None:
        pass

    scheduler.register_job("test", dummy_job, 60)
    await scheduler.start()
    await scheduler.start()  # should not raise
    await scheduler.stop()


async def test_scheduler_stop_when_not_running() -> None:
    scheduler = IngestionScheduler()
    await scheduler.stop()  # should not raise


async def test_scheduler_job_failure_does_not_crash() -> None:
    scheduler = IngestionScheduler()
    call_count = 0

    async def failing_job() -> None:
        nonlocal call_count
        call_count += 1
        raise RuntimeError("job failure")

    scheduler.register_job("failing", failing_job, 1)
    await scheduler.start()
    await asyncio.sleep(0.1)
    await scheduler.stop()
    assert call_count >= 1


__all__ = [
    "test_job_registration",
    "test_job_registration_duplicate_raises",
    "test_job_registration_invalid_interval_raises",
    "test_scheduler_start_stop",
    "test_scheduler_double_start_is_idempotent",
    "test_scheduler_stop_when_not_running",
    "test_scheduler_job_failure_does_not_crash",
]
