"""The photo AI job on the existing Celery app (``app.worker.celery_app``)."""

from __future__ import annotations

import asyncio
from typing import Any

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.infrastructure.config import settings
from app.photoai.detector import load_detector
from app.photoai.jobs import Outcome, PhotoMissing, assess_pending
from app.worker import celery_app

celery_app.conf.beat_schedule["assess-photos"] = {
    "task": "civix.assess_photos",
    "schedule": settings.photo_ai_poll_seconds,
}


def _s3() -> Any:
    import boto3
    from botocore.config import Config  # type: ignore[import-untyped]

    return boto3.client(
        "s3",
        endpoint_url=settings.s3_endpoint_url,
        aws_access_key_id=settings.s3_access_key,
        aws_secret_access_key=settings.s3_secret_key,
        region_name="us-east-1",
        config=Config(signature_version="s3v4"),
    )


async def fetch_from_storage(key: str) -> bytes:
    def read() -> bytes:
        client = _s3()
        try:
            answer = client.get_object(Bucket=settings.s3_bucket_private, Key=key)
        except client.exceptions.NoSuchKey as exc:
            raise PhotoMissing(key) from exc
        return bytes(answer["Body"].read())

    return await asyncio.to_thread(read)


async def run_once() -> Outcome | None:
    status = load_detector()
    if status.detector is None:
        return None  # photo AI is off; reports say "not assessed"
    from app.roadevidence.store import RoadEvidenceBoard, SqlRepository

    # Each task has its own event loop, so connections must not be pooled.
    engine = create_async_engine(settings.effective_database_url, poolclass=NullPool)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    try:
        board = RoadEvidenceBoard(SqlRepository(factory))
        outcome = await assess_pending(
            factory, status.detector, fetch_from_storage, board, batch=settings.photo_ai_batch
        )
        if outcome.assessed or outcome.failed:
            # New photo results change the suggested severity: score those incidents now.
            from app.triage.suggest import refresh_with

            await refresh_with(factory)
        return outcome
    finally:
        await engine.dispose()


@celery_app.task(name="civix.assess_photos", ignore_result=True)  # type: ignore[untyped-decorator]
def assess_photos() -> dict[str, int] | None:
    """Run the damage detector on new report photos (does nothing when photo AI is off)."""
    outcome = asyncio.run(run_once())
    return None if outcome is None else vars(outcome)


__all__ = ["assess_photos", "celery_app", "fetch_from_storage", "run_once"]
