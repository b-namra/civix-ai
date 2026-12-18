"""Complaint letters: complete, in both languages, and free of personal data."""

from __future__ import annotations

from datetime import UTC, datetime

from app.application import complaint_text
from app.application.offices import DEFAULT_OFFICES, WARD_OFFICE
from app.domain.enums import IncidentCategory, IncidentStatus

FACTS = complaint_text.ComplaintFacts(
    reference="3f1c0a52-0000-4000-8000-000000000001",
    category=IncidentCategory.POTHOLE,
    status=IncidentStatus.VERIFIED,
    latitude=27.717,
    longitude=85.324,
    first_reported=datetime(2026, 11, 2, 9, 30, tzinfo=UTC),
    report_count=3,
    office=DEFAULT_OFFICES[WARD_OFFICE],
    ward_code="5",
    ward_name="Baneshwor",
    municipality_name="Kathmandu",
)


def test_english_letter_has_the_facts() -> None:
    text = complaint_text.english(FACTS)
    for expected in (
        "Ward Office",
        "pothole",
        "Ward 5 (Baneshwor), Kathmandu",
        "27.717000, 85.324000",
        "3 citizen reports",
        "2026-11-02",
        FACTS.reference,
        "openstreetmap.org",
    ):
        assert expected in text


def test_nepali_letter_has_the_facts_and_is_nepali() -> None:
    text = complaint_text.nepali(FACTS)
    for expected in (
        "वडा कार्यालय",
        "सडकमा खाल्डो",
        "वडा नं. 5 (Baneshwor), Kathmandu",
        "27.717000, 85.324000",
        "3 वटा नागरिक रिपोर्ट",
        "2026-11-02",
        FACTS.reference,
    ):
        assert expected in text
    devanagari = [c for c in text if "\u0900" <= c <= "\u097f"]
    assert len(devanagari) > 150


def test_every_category_and_status_has_words_in_both_languages() -> None:
    assert set(complaint_text.CATEGORY_EN) == set(IncidentCategory)
    assert set(complaint_text.CATEGORY_NE) == set(IncidentCategory)
    assert set(complaint_text._STATUS_EN) == set(IncidentStatus)
    assert set(complaint_text._STATUS_NE) == set(IncidentStatus)


def test_missing_place_and_date_still_read_properly() -> None:
    bare = complaint_text.ComplaintFacts(
        reference="x",
        category=IncidentCategory.OTHER,
        status=IncidentStatus.DETECTED,
        latitude=1.0,
        longitude=2.0,
        first_reported=None,
        report_count=1,
        office=DEFAULT_OFFICES[WARD_OFFICE],
    )
    assert "1 citizen report" in complaint_text.english(bare)
    assert "None" not in complaint_text.english(bare) + complaint_text.nepali(bare)
