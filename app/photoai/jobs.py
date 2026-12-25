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
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select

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
    assessed = failed = waiting = to_road = 0
    for asset_id, storage_key, observation in rows:
        try:
            image = await fetch(storage_key)
        except PhotoMissing:
            received = observation.received_at or now
            if now - received < MISSING_GIVE_UP:
                waiting += 1
                continue
            await _store(session_factory, asset_id, observation.id, now, error="Photo not uploaded")
            failed += 1
            continue
        try:
            detections = await asyncio.to_thread(detector.detect, image)
        except Exception as exc:  # an unreadable image must not stop the batch
            logger.warning("Photo %s could not be assessed: %s", asset_id, exc)
            await _store(session_factory, asset_id, observation.id, now, error=str(exc)[:500])
            failed += 1
            continue
        found = road_condition(detections)
        condition = None
        if found is not None and observation.road_stretch_id:
            condition, confidence = found
            await board.submit_photo_result(
                observation.road_stretch_id,
                condition,
                confidence,
                observed_at=now,
                media_reference=f"media:{asset_id}",
            )
            to_road += 1
        await _store(
            session_factory,
            asset_id,
            observation.id,
            now,
            detector=detector,
            detections=detections,
            condition=condition,
        )
        assessed += 1
    return Outcome(assessed, failed, waiting, to_road)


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
        db.add(
            PhotoAssessment(
                media_asset_id=asset_id,
                observation_id=observation_id,
                status="FAILED" if error else "ASSESSED",
                model_version=detector.model_version if detector else None,
                detections=[d.as_dict() for d in detections or []],
                road_condition=condition.value if condition else None,
                error=error,
                assessed_at=now,
            )
        )
        await db.commit()


def photo_ai_view(
    photo_count: int, rows: list[PhotoAssessment], off_reason: str | None
) -> dict[str, Any] | None:
    """What a report says about its photos: assessed, pending, failed or not assessed."""
    if photo_count == 0:
        return None
    if rows:
        best = [d for row in rows for d in row.detections]
        best.sort(key=lambda d: -float(d.get("confidence", 0)))
        status = "assessed" if any(r.status == "ASSESSED" for r in rows) else "failed"
        return {
            "status": status,
            "model_version": next((r.model_version for r in rows if r.model_version), None),
            "detections": best[:10],
            "road_condition": next((r.road_condition for r in rows if r.road_condition), None),
            "photos": photo_count,
            "photos_assessed": sum(1 for r in rows if r.status == "ASSESSED"),
        }
    if off_reason is not None:
        return {"status": "not_assessed", "reason": off_reason, "photos": photo_count}
    return {"status": "pending", "photos": photo_count}
