"""The road evidence trust rules, without a database or a map."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.domain.enums import RoadCondition, UserRole
from app.evidence.photo import PhotoResultError, condition_from_prediction
from app.evidence.risk_table import StretchRisk
from app.evidence.service import (
    MemoryEvidenceRepository,
    RoadEvidenceService,
    effects_from_assessments,
    trust_for,
)
from app.evidence.trust import (
    ANONYMOUS_SOURCE,
    Evidence,
    EvidenceKind,
    RoadStatus,
    Trust,
    assess,
)
from app.security.rbac import Principal

pytestmark = pytest.mark.timeout(30)

NOW = datetime(2026, 7, 14, 9, 0, tzinfo=UTC)
ROAD = "way:1:a-b"


def report(
    who: str | None,
    condition: RoadCondition = RoadCondition.IMPASSABLE,
    minutes_ago: float = 5,
) -> Evidence:
    return Evidence(
        id=str(uuid.uuid4()),
        stretch_id=ROAD,
        kind=EvidenceKind.CITIZEN_REPORT,
        trust=Trust.SIGNED_IN if who else Trust.ANONYMOUS,
        condition=condition,
        observed_at=NOW - timedelta(minutes=minutes_ago),
        source_key=f"user:{who}" if who else ANONYMOUS_SOURCE,
    )


def photo(
    who: str, confidence: float = 0.95, condition: RoadCondition = RoadCondition.IMPASSABLE
) -> Evidence:
    return Evidence(
        id=str(uuid.uuid4()),
        stretch_id=ROAD,
        kind=EvidenceKind.PHOTO_MODEL,
        trust=Trust.MODEL,
        condition=condition,
        observed_at=NOW - timedelta(minutes=2),
        source_key=f"user:{who}",
        confidence=confidence,
    )


def closure(ends_in: timedelta | None = timedelta(hours=2)) -> Evidence:
    return Evidence(
        id="official:u1",
        stretch_id=ROAD,
        kind=EvidenceKind.OFFICIAL_CLOSURE,
        trust=Trust.OFFICIAL,
        condition=RoadCondition.IMPASSABLE,
        observed_at=NOW - timedelta(minutes=30),
        source_key="official:u1",
        valid_until=NOW + ends_in if ends_in else None,
    )


def codes(verdict: object) -> set[str]:
    return {reason.code for reason in verdict.reasons}  # type: ignore[attr-defined]


def test_an_official_closure_always_wins() -> None:
    crowd = [report(f"p{i}", RoadCondition.PASSABLE) for i in range(10)]
    verdict = assess(ROAD, [closure(), *crowd], NOW)
    assert verdict.status is RoadStatus.CLOSED
    assert verdict.confidence == 1.0
    assert {"OFFICIAL_CLOSURE", "OFFICIAL_OVERRIDES"} <= codes(verdict)
    # Once it has ended, the crowd's view counts again.
    ended = assess(ROAD, [closure(ends_in=-timedelta(minutes=1)), *crowd], NOW)
    assert ended.status is RoadStatus.OPEN


def test_several_independent_people_beat_one() -> None:
    two_vs_one = [report("a"), report("b"), report("c", RoadCondition.PASSABLE)]
    verdict = assess(ROAD, two_vs_one, NOW)
    assert verdict.status is RoadStatus.IMPASSABLE
    assert "CORROBORATED_BLOCKED" in codes(verdict)
    assert verdict.blocks_routes

    one_vs_one = assess(ROAD, [report("a"), report("c", RoadCondition.PASSABLE)], NOW)
    assert one_vs_one.status is not RoadStatus.IMPASSABLE
    assert not one_vs_one.blocks_routes

    alone = assess(ROAD, [report("a")], NOW)
    assert alone.status is RoadStatus.CAUTION
    assert "SINGLE_SOURCE" in codes(alone)


def test_the_same_person_reporting_twice_is_one_source() -> None:
    verdict = assess(
        ROAD, [report("a"), report("a", minutes_ago=1), report("a", minutes_ago=3)], NOW
    )
    assert verdict.status is RoadStatus.CAUTION


def test_one_photo_alone_never_closes_a_road() -> None:
    verdict = assess(ROAD, [photo("a", confidence=1.0)], NOW)
    assert verdict.status is RoadStatus.CAUTION
    assert not verdict.blocks_routes
    assert "PHOTO_ALONE" in codes(verdict)
    # A person's photo plus their own report is still one person.
    same_person = assess(ROAD, [photo("a"), report("a")], NOW)
    assert same_person.status is RoadStatus.CAUTION


def test_anonymous_reports_count_once_and_never_close_a_road() -> None:
    crowd = [report(None, minutes_ago=i) for i in range(50)]
    verdict = assess(ROAD, crowd, NOW)
    assert verdict.status is RoadStatus.CAUTION
    assert not verdict.blocks_routes
    assert "ANONYMOUS_COUNTED_ONCE" in codes(verdict)
    assert "MAP_ONLY" in codes(verdict)
    assert effects_from_assessments([verdict]) == []  # shown on the map, routes unchanged
    # Anonymous plus one signed-in person: two sources, but nobody else signed in
    # backs them, so still not enough to block.
    mixed = assess(ROAD, [*crowd, report("a")], NOW)
    assert mixed.status is RoadStatus.CAUTION


def test_anonymous_requests_can_never_be_official() -> None:
    assert trust_for(None) == (Trust.ANONYMOUS, ANONYMOUS_SOURCE)
    official = Principal(uuid.uuid4(), UserRole.SYSTEM_ADMIN, None)
    trust, source = trust_for(official)
    assert trust is Trust.SIGNED_IN  # a report through this door is never OFFICIAL
    assert source.startswith("user:")


def test_evidence_fades_with_age() -> None:
    fresh = assess(ROAD, [report("a"), report("b")], NOW)
    assert fresh.status is RoadStatus.IMPASSABLE
    older = assess(ROAD, [report("a", minutes_ago=150), report("b", minutes_ago=150)], NOW)
    assert older.status is not RoadStatus.IMPASSABLE
    assert older.confidence < fresh.confidence or older.status is not fresh.status
    gone = assess(ROAD, [report("a", minutes_ago=300), report("b", minutes_ago=300)], NOW)
    assert gone.status is RoadStatus.UNKNOWN
    assert "TOO_OLD" in codes(gone)


def test_the_risk_table_alone_suggests_caution_only() -> None:
    risky = StretchRisk(ROAD, 0.9, 0.9, NOW - timedelta(hours=1), "test")
    verdict = assess(ROAD, [], NOW, risk=risky)
    assert verdict.status is RoadStatus.CAUTION
    assert "RISK_TABLE" in codes(verdict)
    low = StretchRisk(ROAD, 0.1, 0.9, NOW - timedelta(hours=1), "test")
    assert assess(ROAD, [], NOW, risk=low).status is not RoadStatus.CAUTION


def test_photo_contract() -> None:
    prediction = {
        "contract_version": "1.0.0",
        "model_version": "test",
        "water_depth": {"assessed": True, "value": "knee", "confidence": 0.8},
        "passability": {"car": {"assessed": True, "value": "no", "confidence": 0.9}},
    }
    assert condition_from_prediction(prediction) == (RoadCondition.IMPASSABLE, 0.9)
    unsure = {
        "contract_version": "1.0.0",
        "model_version": "test",
        "passability": {"car": {"assessed": True, "value": "unsure", "confidence": 0.9}},
    }
    assert condition_from_prediction(unsure) is None
    with pytest.raises(PhotoResultError):
        condition_from_prediction({"contract_version": "2.0.0", "model_version": "x"})


@pytest.mark.asyncio
async def test_the_service_stores_each_verdict_with_its_reasons() -> None:
    repo = MemoryEvidenceRepository()
    service = RoadEvidenceService(repo, cache_seconds=0)
    people = [Principal(uuid.uuid4(), UserRole.CITIZEN, None) for _ in range(2)]
    _, first = await service.submit_report(
        principal=people[0], stretch_id=ROAD, condition=RoadCondition.IMPASSABLE, now=NOW
    )
    assert first.status is RoadStatus.CAUTION
    _, second = await service.submit_report(
        principal=people[1], stretch_id=ROAD, condition=RoadCondition.IMPASSABLE, now=NOW
    )
    assert second.status is RoadStatus.IMPASSABLE
    history = await service.history(ROAD)
    assert [row["status"] for row in history] == ["IMPASSABLE", "CAUTION"]
    assert history[0]["reasons"] and len(history[0]["evidence_ids"]) == 2
    effects = await service.effects(NOW)
    assert [effect.kind for effect in effects] == ["CLOSED"]
    # A photo result goes through the Python interface, counted as its uploader.
    item, _ = await service.submit_photo_result(
        stretch_id=ROAD,
        prediction={
            "contract_version": "1.0.0",
            "model_version": "test",
            "passability": {"car": {"assessed": True, "value": "no", "confidence": 0.9}},
        },
        uploader=people[0],
        now=NOW,
    )
    assert item is not None and item.source_key == f"user:{people[0].user_id}"
