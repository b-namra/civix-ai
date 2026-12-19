"""Road-condition evidence policy and lifecycle management."""

from __future__ import annotations

from datetime import UTC, datetime

from app.domain.enums import EvidenceStatus, RoadCondition
from app.infrastructure.config import settings
from app.routing.types import EvidenceRecord


def effective_status(record: EvidenceRecord, now: datetime | None = None) -> EvidenceStatus:
    moment = now or datetime.now(tz=UTC)
    if record.status in {EvidenceStatus.REJECTED, EvidenceStatus.EXPIRED}:
        return record.status
    if record.expires_at <= moment:
        return EvidenceStatus.EXPIRED
    return record.status


def influences_routing(record: EvidenceRecord, now: datetime | None = None) -> bool:
    if effective_status(record, now) != EvidenceStatus.VERIFIED:
        return False
    return (
        record.condition != RoadCondition.PASSABLE
        or record.confidence is None
        or record.confidence >= 0.5
    )


def is_hard_closure(record: EvidenceRecord, now: datetime | None = None) -> bool:
    """Only verified, unexpired IMPASSABLE evidence closes a road.

    The claimed source and confidence never matter here: both can come from an
    untrusted client, so a PENDING record can't close a road whatever it says.
    """
    return (
        record.condition == RoadCondition.IMPASSABLE
        and effective_status(record, now) == EvidenceStatus.VERIFIED
    )


def condition_multiplier(records: list[EvidenceRecord], segment_id: str, now: datetime) -> float:
    applicable = [
        record
        for record in records
        if record.physical_segment_id == segment_id and influences_routing(record, now)
    ]
    if not applicable:
        return 1.0
    return max(
        settings.routing_condition_multipliers[record.condition.value] for record in applicable
    )
