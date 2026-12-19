"""The road evidence rules: who wins, who counts, and how old evidence fades."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.domain.enums import RoadCondition as C
from app.roadevidence.rules import (
    OfficialFact,
    RainTotals,
    Report,
    RiskReading,
    Source,
    Status,
    assess,
)

NOW = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)
STRETCH = "stretch-1"


def citizen(user: str, condition: C = C.IMPASSABLE, minutes: float = 5, n: int = 0) -> Report:
    return Report(
        f"c-{user}-{n}", Source.CITIZEN, condition, NOW - timedelta(minutes=minutes), reporter=user
    )


def anonymous(n: int, condition: C = C.IMPASSABLE) -> Report:
    return Report(f"a-{n}", Source.ANONYMOUS, condition, NOW - timedelta(minutes=1))


def photo(condition: C = C.IMPASSABLE, confidence: float = 1.0, minutes: float = 5) -> Report:
    return Report(
        f"p-{minutes}-{condition.value}",
        Source.PHOTO_MODEL,
        condition,
        NOW - timedelta(minutes=minutes),
        confidence=confidence,
    )


def status(**kwargs: object) -> Status:
    return assess(STRETCH, NOW, **kwargs).status  # type: ignore[arg-type]


def test_no_evidence_is_unknown_not_open() -> None:
    result = assess(STRETCH, NOW)
    assert (result.status, result.confidence) == (Status.UNKNOWN, 0.0)
    assert result.reasons[0].code == "NO_EVIDENCE"


def test_an_official_closure_always_wins() -> None:
    closure = [OfficialFact("u1", blocked=True, kind="CLOSED", cause="FLOOD")]
    # Fifty citizens and photos saying it is passable change nothing.
    crowd = [citizen(f"u{i}", C.PASSABLE) for i in range(50)] + [photo(C.PASSABLE)] * 3
    result = assess(STRETCH, NOW, official=closure, reports=crowd)
    assert (result.status, result.confidence) == (Status.CLOSED, 1.0)
    assert {r.code for r in result.reasons} == {"OFFICIAL_CLOSURE", "OFFICIAL_OVERRIDES"}
    assert result.reasons[0].ref == "u1"


def test_an_official_slowdown_cannot_be_turned_into_a_closure_by_citizens() -> None:
    slow = [OfficialFact("u2", blocked=False, kind="SLOW")]
    crowd = [citizen(f"u{i}") for i in range(10)]
    assert status(official=slow, reports=crowd) is Status.CAUTION


def test_anonymous_reports_never_count_however_many() -> None:
    assert status(reports=[anonymous(i) for i in range(500)]) is Status.UNKNOWN
    result = assess(STRETCH, NOW, reports=[anonymous(i) for i in range(500)])
    assert result.reasons[0].code == "ANONYMOUS_IGNORED"
    assert result.inputs["anonymous_ignored"] == 500
    # A citizen report with no signed-in user is anonymous too, whatever it claims.
    claimed = Report("x", Source.CITIZEN, C.IMPASSABLE, NOW, reporter=None)
    assert status(reports=[claimed]) is Status.UNKNOWN


def test_anonymous_reports_add_nothing_to_real_citizens() -> None:
    one = [citizen("u1")]
    assert status(reports=one + [anonymous(i) for i in range(50)]) is Status.CAUTION


def test_one_citizen_is_a_caution_several_independent_citizens_block() -> None:
    assert status(reports=[citizen("u1")]) is Status.CAUTION
    two = assess(STRETCH, NOW, reports=[citizen("u1"), citizen("u2")])
    assert two.status is Status.LIKELY_BLOCKED
    assert two.confidence > 0.5
    assert "INDEPENDENT_CITIZENS" in {r.code for r in two.reasons}


def test_the_same_citizen_reporting_again_does_not_count_twice() -> None:
    spam = [citizen("u1", n=i, minutes=i + 1) for i in range(20)]
    result = assess(STRETCH, NOW, reports=spam)
    assert result.status is Status.CAUTION
    assert result.inputs["independent_blockers"] == 1
    assert "NEEDS_MORE_CITIZENS" not in {r.code for r in result.reasons}


def test_one_photo_alone_never_closes_a_road() -> None:
    assert status(reports=[photo(confidence=1.0)]) is Status.CAUTION
    # Even a hundred photo results are capped, and cannot reach "blocked" alone.
    assert status(reports=[photo(minutes=i / 10) for i in range(100)]) is Status.CAUTION


def test_a_photo_plus_one_citizen_is_still_not_a_closure() -> None:
    # Fresh evidence: the two together pass the blocking score, yet one citizen is not enough.
    result = assess(STRETCH, NOW, reports=[citizen("u1", minutes=0), photo(minutes=0)])
    assert result.inputs["block_score"] >= 0.5
    assert result.status is Status.CAUTION
    assert "NEEDS_MORE_CITIZENS" in {r.code for r in result.reasons}


def test_a_photo_with_two_citizens_agrees_with_them() -> None:
    result = assess(STRETCH, NOW, reports=[citizen("u1"), citizen("u2"), photo()])
    assert result.status is Status.LIKELY_BLOCKED


def test_evidence_decays_and_then_disappears() -> None:
    fresh = assess(STRETCH, NOW, reports=[citizen("u1", minutes=1), citizen("u2", minutes=1)])
    old = assess(STRETCH, NOW, reports=[citizen("u1", minutes=200), citizen("u2", minutes=200)])
    gone = assess(STRETCH, NOW, reports=[citizen("u1", minutes=400), citizen("u2", minutes=400)])
    assert fresh.status is Status.LIKELY_BLOCKED
    assert old.status is not Status.LIKELY_BLOCKED  # too faded to call it blocked
    assert 0 < old.inputs["block_score"] < fresh.inputs["block_score"]
    assert gone.status is Status.UNKNOWN


def test_one_report_weighs_half_after_a_half_life() -> None:
    a = assess(STRETCH, NOW, reports=[citizen("u1", minutes=0)])
    b = assess(STRETCH, NOW, reports=[citizen("u1", minutes=90)])
    assert abs(b.reasons[-1].weight - a.reasons[-1].weight / 2) < 1e-9


def test_passable_reports_count_against_blocked_ones() -> None:
    blocked = [citizen("b1"), citizen("b2")]
    many_fine = [citizen(f"f{i}", C.PASSABLE) for i in range(4)]
    assert status(reports=blocked + many_fine) is not Status.LIKELY_BLOCKED
    four_blocked = [citizen(f"b{i}") for i in range(4)]
    assert status(reports=four_blocked + [citizen("f1", C.PASSABLE)]) is Status.LIKELY_BLOCKED


def test_difficult_is_a_weaker_claim_than_blocked() -> None:
    reports = [citizen("u1", C.DIFFICULT), citizen("u2", C.DIFFICULT)]
    assert status(reports=reports) is Status.CAUTION


def test_only_passable_reports_give_open() -> None:
    result = assess(STRETCH, NOW, reports=[citizen("u1", C.PASSABLE)])
    assert result.status is Status.OPEN and result.confidence > 0.9


def test_the_risk_table_raises_suspicion_but_never_blocks() -> None:
    risk = RiskReading(STRETCH, 1.0, 1.0, True, NOW - timedelta(hours=1))
    wet = RainTotals(40.0, 40.0)
    result = assess(STRETCH, NOW, risk=risk, rain=wet)
    assert result.status is Status.CAUTION
    assert result.reasons[0].code == "RISK_TABLE"
    # With one citizen it still needs a second one to call the road blocked.
    assert assess(STRETCH, NOW, risk=risk, rain=wet, reports=[citizen("u1")]).status is (
        Status.CAUTION
    )
    # A stale reading fades out.
    old = RiskReading(STRETCH, 1.0, 1.0, True, NOW - timedelta(days=5))
    assert assess(STRETCH, NOW, risk=old, rain=wet).status is Status.UNKNOWN
    # No rain, no effect; not assessed, no signal.
    assert assess(STRETCH, NOW, risk=risk).reasons[0].code == "RISK_NO_RAIN"
    unassessed = RiskReading(STRETCH, 1.0, 1.0, False, NOW)
    assert assess(STRETCH, NOW, risk=unassessed, rain=wet).status is Status.UNKNOWN


def test_every_assessment_explains_itself() -> None:
    result = assess(STRETCH, NOW, reports=[citizen("u1"), anonymous(1), photo()])
    codes = {r.code for r in result.reasons}
    assert {"CITIZEN_BLOCKED", "PHOTO_BLOCKED", "ANONYMOUS_IGNORED"} <= codes
    assert all(r.text for r in result.reasons)
    assert all(set(d) >= {"code", "text", "source", "weight"} for d in result.reasons_as_dicts())
