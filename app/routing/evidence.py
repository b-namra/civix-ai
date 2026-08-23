"""Road-condition evidence policy and lifecycle management."""

from __future__ import annotations

from datetime import UTC, datetime

from app.domain.enums import EvidenceStatus, RoadCondition, RoadEvidenceSource
from app.infrastructure.config import settings
from app.routing.types import EvidenceRecord

TRUSTED_CLOSURE_SOURCES = {
    RoadEvidenceSource.MUNICIPALITY_REPORT,
    RoadEvidenceSource.EMERGENCY_SERVICE_REPORT,
    RoadEvidenceSource.SENSOR_OBSERVATION,
}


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
    if (
        record.condition != RoadCondition.IMPASSABLE
        or effective_status(record, now) == EvidenceStatus.EXPIRED
    ):
        return False
    if record.status == EvidenceStatus.VERIFIED:
        return True
    return (
        record.source_type in TRUSTED_CLOSURE_SOURCES
        and (record.confidence or 0.0) >= settings.routing_trusted_closure_confidence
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
