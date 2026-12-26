"""The photo AI job: run the detector on new report photos and pass the result on.

For each photo of a recent citizen observation that has no assessment yet:

1. fetch the photo from object storage (skip it for now if it isn't uploaded yet;
   after ``MISSING_GIVE_UP`` it is recorded as FAILED);
2. run the detector and store the classes, boxes, confidences and model version;
3. if the observation is linked to a road and the strongest detection means
   something for passing (``CLASS_CONDITION``), give it to road evidence as a
   photo-model result. The existing rules decide what it is worth: photo weight
   is capped and one photo can never close, or even mark as blocked, a road.

When photo AI is off (no ``CIVIX_DAMAGE_MODEL``) the job does nothing, and the
reports say their photos were not assessed.

A photo is analysed once. Each run holds a PostgreSQL advisory lock on a photo while
it works on it, so a second run at the same time skips that photo, and a run checks
again that no result was stored before it starts. If a run dies, its connection
closes and the lock goes with it, so nothing is left stuck. The job runs as soon as a
report's photos are uploaded (``app.photoai.trigger``) and every
``PHOTO_AI_POLL_SECONDS`` as a backup.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, text

from app.domain.core_models import MediaAsset, ObservationMedia
from app.domain.enums import RoadCondition
from app.domain.models import Observation
from app.photoai.detector import Detection, Detector
from app.photoai.models import PhotoAssessment
from app.roadevidence.store import RoadEvidenceBoard

logger = logging.getLogger(__name__)

#: Photos of observations older than this are not looked at any more.
LOOK_BACK = timedelta(days=2)
#: A photo still missing from storage this long after its report is given up on.
MISSING_GIVE_UP = timedelta(hours=1)
#: The first key of the advisory lock a run holds on a photo while it works on it.
PHOTO_LOCK_CLASS = 41_000

#: What a detected class means for getting through. UNCALIBRATED. Keys are class
#: names, lower case with spaces as underscores. Cracks say nothing about passing:
#: ``crack`` (the final damage model's second class), ``longitudinal_crack``,
#: ``transverse_crack``, ``d00`` and ``d10`` are left out on purpose, so a photo of a
#: crack is stored as road damage but gives road evidence nothing. ``alligator_crack``
#: (``d20``) is broken surface, so it counts like a pothole.
CLASS_CONDITION: dict[str, RoadCondition] = {
    "pothole": RoadCondition.DIFFICULT,
    "alligator_crack": RoadCondition.DIFFICULT,
    "d40": RoadCondition.DIFFICULT,  # RDD2022 code for pothole
    "d20": RoadCondition.DIFFICULT,  # RDD2022 code for alligator crack
    "waterlogging": RoadCondition.DIFFICULT,
    "flood": RoadCondition.DANGEROUS,
    "fallen_tree": RoadCondition.IMPASSABLE,
    # Photo AI contract 2.0 classes. Garbage, illegal dumping and other say nothing.
    "road_damage": RoadCondition.DIFFICULT,
    #: An obstruction may be a whole tree or a pile of sand: a photo alone says difficult.
    "obstruction": RoadCondition.DIFFICULT,
}


class PhotoMissing(Exception):
    """The photo isn't in object storage (not uploaded yet, or never)."""


Fetch = Callable[[str], Awaitable[bytes]]


def _key(label: str) -> str:
    return label.strip().lower().replace(" ", "_").replace("-", "_")


def road_condition(detections: list[Detection]) -> tuple[RoadCondition, float] | None:
    """The condition and confidence of the strongest detection that means something."""
    for detection in sorted(detections, key=lambda d: -d.confidence):
        condition = CLASS_CONDITION.get(_key(detection.label))
        if condition is not None:
            return condition, detection.confidence
    return None


@dataclass(frozen=True)
class Outcome:
    assessed: int = 0
    failed: int = 0
    waiting: int = 0
    to_road: int = 0

    def __add__(self, other: Outcome) -> Outcome:
        return Outcome(
            self.assessed + other.assessed,
            self.failed + other.failed,
            self.waiting + other.waiting,
            self.to_road + other.to_road,
        )


async def assess_pending(
    session_factory: Callable[[], Any],
    detector: Detector,
    fetch: Fetch,
    board: RoadEvidenceBoard,
    *,
    now: datetime | None = None,
    batch: int = 20,
) -> Outcome:
    now = now or datetime.now(UTC)
    async with session_factory() as db:
        rows = (
            await db.execute(
                select(ObservationMedia.media_asset_id, MediaAsset.storage_key, Observation)
                .join(MediaAsset, MediaAsset.id == ObservationMedia.media_asset_id)
                .join(Observation, Observation.id == ObservationMedia.observation_id)
                .outerjoin(
                    PhotoAssessment,
                    PhotoAssessment.media_asset_id == ObservationMedia.media_asset_id,
                )
                .where(
                    PhotoAssessment.media_asset_id.is_(None),
                    MediaAsset.mime_type.like("image/%"),
                    Observation.received_at >= now - LOOK_BACK,
                )
                .order_by(Observation.received_at)
                .limit(batch)
            )
        ).all()
    totals = Outcome()
    for asset_id, storage_key, observation in rows:
        async with session_factory() as lock:
            if not await _lock(lock, asset_id):
                continue  # another run is on this photo
            try:
                if await lock.get(PhotoAssessment, asset_id) is not None:
                    continue  # another run finished it after this one listed it
                done = await _assess_one(
                    session_factory,
                    detector,
                    fetch,
                    board,
                    asset_id,
                    storage_key,
                    observation,
                    now,
                )
            finally:
                # Unlock before the commit: the lock lives on this session's connection,
                # which a commit may hand back to the pool.
                await _unlock(lock, asset_id)
                await lock.commit()
        totals = totals + done
    return totals


async def _assess_one(
    session_factory: Callable[[], Any],
    detector: Detector,
    fetch: Fetch,
    board: RoadEvidenceBoard,
    asset_id: uuid.UUID,
    storage_key: str,
    observation: Observation,
    now: datetime,
) -> Outcome:
    """Fetch, detect, store and pass on one photo, under its lock."""
    try:
        image = await fetch(storage_key)
    except PhotoMissing:
        received = observation.received_at or now
        if now - received < MISSING_GIVE_UP:
            return Outcome(waiting=1)
        await _store(session_factory, asset_id, observation.id, now, error="Photo not uploaded")
        return Outcome(failed=1)
    try:
        detections = await asyncio.to_thread(detector.detect, image)
    except Exception as exc:  # an unreadable image must not stop the batch
        logger.warning("Photo %s could not be assessed: %s", asset_id, exc)
        await _store(session_factory, asset_id, observation.id, now, error=str(exc)[:500])
        return Outcome(failed=1)
    found = road_condition(detections)
    condition = found[0] if found is not None and observation.road_stretch_id else None
    # Stored before road evidence: a photo is never analysed or counted twice.
    await _store(
        session_factory,
        asset_id,
        observation.id,
        now,
        detector=detector,
        detections=detections,
        condition=condition,
    )
    if found is not None and condition is not None and observation.road_stretch_id:
        await board.submit_photo_result(
            observation.road_stretch_id,
            condition,
            found[1],
            observed_at=now,
            media_reference=f"media:{asset_id}",
        )
        return Outcome(assessed=1, to_road=1)
    return Outcome(assessed=1)


async def _lock(db: Any, asset_id: uuid.UUID) -> bool:
    """Take this run's lock on the photo, held on ``db``'s connection until unlocked."""
    return bool(
        await db.scalar(
            text("SELECT pg_try_advisory_lock(:cls, hashtext(:asset))"),
            {"cls": PHOTO_LOCK_CLASS, "asset": str(asset_id)},
        )
    )


async def _unlock(db: Any, asset_id: uuid.UUID) -> None:
    await db.execute(
        text("SELECT pg_advisory_unlock(:cls, hashtext(:asset))"),
        {"cls": PHOTO_LOCK_CLASS, "asset": str(asset_id)},
    )


async def _store(
    session_factory: Callable[[], Any],
    asset_id: uuid.UUID,
    observation_id: uuid.UUID,
    now: datetime,
    *,
    detector: Detector | None = None,
    detections: list[Detection] | None = None,
    condition: RoadCondition | None = None,
    error: str | None = None,
) -> None:
    async with session_factory() as db:
        row = await db.get(PhotoAssessment, asset_id)
        if row is None:
            row = PhotoAssessment(media_asset_id=asset_id, observation_id=observation_id)
            db.add(row)
        row.status = "FAILED" if error else "ASSESSED"
        row.model_version = detector.model_version if detector else None
        row.detections = [
            {**d.as_dict(), "media_asset_id": str(asset_id)} for d in detections or []
        ]
        row.road_condition = condition.value if condition else None
        row.error = error
        row.assessed_at = now
        await db.commit()


def photo_ai_view(
    photo_count: int,
    rows: list[PhotoAssessment],
    off_reason: str | None,
    photo_order: list[str] | None = None,
) -> dict[str, Any] | None:
    """What a report says about its photos: assessed, pending, failed or not assessed.

    ``detections`` is the report's strongest boxes across all its photos, each with
    ``media_asset_id``, the photo it was found on. ``per_photo`` lists each photo that
    has a result, in the report's photo order when ``photo_order`` is given. Results
    stored before ``media_asset_id`` was kept on each box get it from their row, so old
    results read the same way.
    """
    if photo_count == 0:
        return None
    done = list(rows)
    if done:
        if photo_order:
            order = {asset: i for i, asset in enumerate(photo_order)}
            done.sort(key=lambda r: order.get(str(r.media_asset_id), len(order)))
        place = {asset: i for i, asset in enumerate(photo_order or [])}
        boxes: dict[str, list[dict[str, Any]]] = {
            str(r.media_asset_id): [
                {**d, "media_asset_id": str(r.media_asset_id)} for d in r.detections
            ]
            for r in done
        }
        per_photo = [
            {
                "media_asset_id": str(r.media_asset_id),
                "position": place.get(str(r.media_asset_id)),
                "status": "assessed" if r.status == "ASSESSED" else "failed",
                "road_condition": r.road_condition,
                "detections": boxes[str(r.media_asset_id)],
            }
            for r in done
        ]
        best = [d for found in boxes.values() for d in found]
        best.sort(key=lambda d: -float(d.get("confidence", 0)))
        status = "assessed" if any(r.status == "ASSESSED" for r in done) else "failed"
        return {
            "status": status,
            "model_version": next((r.model_version for r in done if r.model_version), None),
            "detections": best[:10],
            "road_condition": next((r.road_condition for r in done if r.road_condition), None),
            "photos": photo_count,
            "photos_assessed": sum(1 for r in done if r.status == "ASSESSED"),
            "per_photo": per_photo,
        }
    if off_reason is not None:
        return {"status": "not_assessed", "reason": off_reason, "photos": photo_count}
    return {"status": "pending", "photos": photo_count}
