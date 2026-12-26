"""Suggested severity and priority: simple rules, missing inputs listed, never guessed."""

from __future__ import annotations

from dataclasses import replace

import pytest

from app.triage import rules
from app.triage.rules import Inputs, suggest

pytestmark = pytest.mark.timeout(10)

KNOWN = Inputs(
    category="POTHOLE",
    people=1,
    reports_without_account=0,
    age_days=0.2,
    potholes=2,
    largest_pothole_share=0.12,
    cracks=0,
    photos_checked=1,
    road_class="primary",
    near_health="Bir Hospital",
    near_school=None,
    facilities_loaded=True,
)


def _texts(part: dict) -> list[str]:
    return [r["text"] for r in part["reasons"]]


def test_a_single_text_report_is_not_scored_and_says_what_is_missing() -> None:
    bare = Inputs(category="POTHOLE", people=1, reports_without_account=0, age_days=0)
    found = suggest(bare)
    assert found["status"] == "NOT_SCORED" and found["label"] == "Not scored yet"
    assert found["severity"] is None and found["priority"] is None
    assert found["basis"] == "SUGGESTED_BY_RULES"
    assert found["missing"] == ["Photo check"]
    waiting = suggest(replace(bare, photos_waiting=1))
    assert waiting["missing"] == ["Photo check (a photo is waiting to be checked)"]
    garbage = suggest(replace(bare, category="GARBAGE"))
    assert garbage["status"] == "NOT_SCORED" and garbage["missing"] == []


def test_a_checked_photo_scores_it_with_plain_reasons() -> None:
    found = suggest(KNOWN)
    assert found["status"] == "SCORED" and found["label"] == "Suggested by rules"
    sev = found["severity"]
    # 30 base + 2 potholes (20) + a large one (15)
    assert sev["points"] == 65 and sev["value"] == 0.65 and sev["band"] == "medium"
    assert _texts(sev) == [
        "Pothole reported",
        "Photo check found 2 potholes",
        "A large pothole fills much of the photo",
    ]
    pri = found["priority"]
    # half of 65 (33 rounded) + 1 person (0) + primary road 15 + hospital 10 + today 0
    assert pri["points"] == 58 and pri["value"] == 0.58
    assert "On a primary road" in _texts(pri)
    assert "Bir Hospital is within 300 m" in _texts(pri)
    assert found["missing"] == []


def test_a_crack_counts_little_and_nothing_found_adds_nothing() -> None:
    crack = suggest(replace(KNOWN, potholes=0, largest_pothole_share=0.0, cracks=3))
    assert crack["severity"]["points"] == rules.CATEGORY_POINTS["POTHOLE"] + rules.CRACK_POINTS
    assert "a crack counts little" in _texts(crack["severity"])[1]
    clean = suggest(replace(KNOWN, potholes=0, largest_pothole_share=0.0, cracks=0))
    assert clean["severity"]["points"] == rules.CATEGORY_POINTS["POTHOLE"]


def test_more_people_and_age_raise_priority() -> None:
    base = suggest(KNOWN)["priority"]["points"]
    many = suggest(replace(KNOWN, people=5, reports_without_account=2))
    assert many["priority"]["points"] == base + 15
    assert "plus 2 reports without an account" in _texts(many["priority"])[1]
    old = suggest(replace(KNOWN, age_days=40))
    assert old["priority"]["points"] == base + 10
    assert "Open for 40 days" in _texts(old["priority"])


def test_two_people_are_enough_evidence_without_a_photo() -> None:
    found = suggest(
        Inputs(category="ROAD_OBSTRUCTION", people=2, reports_without_account=0, age_days=0)
    )
    assert found["status"] == "SCORED" and found["severity"]["points"] == 40
    assert set(found["missing"]) == {
        "Road class (the road map is not loaded)",
        "Nearby hospitals and schools (the facility map is not loaded)",
    }


def test_waterlogging_uses_rain_and_the_flood_prone_road() -> None:
    wet = Inputs(
        category="WATERLOGGING",
        people=1,
        reports_without_account=0,
        age_days=0,
        rain_mm_24h=62,
        flood_prone_percentile=91,
        road_class="",
        facilities_loaded=True,
    )
    found = suggest(wet)
    assert found["severity"]["points"] == 30 + 20 + 10
    assert "Heavy rain here: 62 mm in 24 hours" in _texts(found["severity"])
    assert "No mapped road within 30 m" in _texts(found["priority"])
    dry_feed = suggest(replace(wet, rain_mm_24h=None, flood_prone_percentile=None))
    assert dry_feed["status"] == "NOT_SCORED"  # one report and no rain reading
    assert "Recent rain (the rain feed is not available)" in dry_feed["missing"]


def test_scores_stay_within_0_and_100() -> None:
    worst = replace(
        KNOWN,
        category="SINKHOLE",
        potholes=9,
        largest_pothole_share=0.9,
        people=20,
        age_days=400,
        near_school="School",
    )
    found = suggest(worst)
    assert found["severity"]["points"] == 100 and found["priority"]["points"] <= 100
