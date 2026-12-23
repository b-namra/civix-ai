"""Naming a point from the map: only names the map holds, never a made-up one."""

from __future__ import annotations

from app.places.describe import split_names, ward_number


def test_a_devanagari_name_is_the_nepali_name_and_english_stays_empty() -> None:
    assert split_names("कुमारी मार्ग", None, None) == (None, "कुमारी मार्ग")


def test_a_latin_name_is_the_english_name_and_nepali_stays_empty() -> None:
    assert split_names("Kanti Path", None, None) == ("Kanti Path", None)


def test_names_the_map_holds_are_kept() -> None:
    assert split_names("Kanti Path", "Kanti Path", "कान्ति पथ") == ("Kanti Path", "कान्ति पथ")


def test_ward_number_comes_from_the_name() -> None:
    assert ward_number("Kathmandu-29") == 29
    assert ward_number("Kathmandu-01") == 1
    assert ward_number("Somewhere") is None
