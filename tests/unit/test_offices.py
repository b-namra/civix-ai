"""The office table: defaults, overrides from a municipality, and bad config."""

from __future__ import annotations

from app.application.offices import (
    DEFAULT_CATEGORY_OFFICES,
    DEFAULT_OFFICES,
    DEPARTMENT_OF_ROADS,
    ELECTRICITY_AUTHORITY,
    MUNICIPALITY,
    WARD_OFFICE,
    WATER_UTILITY,
    office_table,
    suggest_office,
)
from app.domain.enums import IncidentCategory


def test_every_category_has_a_default_office() -> None:
    assert set(DEFAULT_CATEGORY_OFFICES) == set(IncidentCategory)
    assert set(DEFAULT_CATEGORY_OFFICES.values()) <= set(DEFAULT_OFFICES)


def test_suggestions_are_drafts_with_a_reason() -> None:
    suggestion = suggest_office(office_table(), category=IncidentCategory.POTHOLE)
    assert (suggestion.office.key, suggestion.draft) == (MUNICIPALITY, True)
    assert "POTHOLE" in suggestion.basis


def test_road_class_and_utility_subtype_change_the_office() -> None:
    table = office_table()
    on_trunk = suggest_office(table, category=IncidentCategory.POTHOLE, road_class="trunk")
    assert on_trunk.office.key == DEPARTMENT_OF_ROADS
    # A road class only matters for road problems.
    dumping = suggest_office(table, category=IncidentCategory.ILLEGAL_DUMPING, road_class="trunk")
    assert dumping.office.key == WARD_OFFICE

    def utility(subtype: str | None) -> str:
        found = suggest_office(table, category=IncidentCategory.UTILITY_DISRUPTION, subtype=subtype)
        return found.office.key

    assert utility("Water pipe leak") == WATER_UTILITY
    assert utility("Fallen power line") == ELECTRICITY_AUTHORITY
    assert utility("something else") == WARD_OFFICE
    assert utility(None) == WARD_OFFICE


def test_a_municipality_can_override_rows_and_names() -> None:
    table = office_table(
        {
            "responsible_offices": {
                "categories": {"POTHOLE": "WARD_OFFICE"},
                "road_classes": {"primary": "DEPARTMENT_OF_ROADS"},
                "offices": {"WARD_OFFICE": {"name_en": "Ward 5 Office", "name_ne": "वडा नं. ५"}},
            }
        }
    )
    suggestion = suggest_office(table, category=IncidentCategory.POTHOLE)
    assert (suggestion.office.key, suggestion.office.name_en) == (WARD_OFFICE, "Ward 5 Office")
    primary = suggest_office(table, category=IncidentCategory.POTHOLE, road_class="primary")
    assert primary.office.key == DEPARTMENT_OF_ROADS


def test_bad_configuration_falls_back_to_the_defaults() -> None:
    for broken in (
        None,
        {},
        {"responsible_offices": "nonsense"},
        {
            "responsible_offices": {
                "categories": {"POTHOLE": "NO_SUCH_OFFICE", "NOPE": "WARD_OFFICE"}
            }
        },
        {"responsible_offices": {"offices": {"WARD_OFFICE": {"name_en": ""}, "X": 1}}},
    ):
        table = office_table(broken)
        assert suggest_office(table, category=IncidentCategory.POTHOLE).office.key == MUNICIPALITY
        assert table.offices["WARD_OFFICE"].name_en == "Ward Office"
