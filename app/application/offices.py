"""Which office is probably responsible for a problem. A draft, never a decision.

The tables below are a starting point written by the project team, not verified
against how any municipality actually divides work. A municipality can replace
any row through ``Municipality.configuration["responsible_offices"]``::

    {
      "categories":   {"ILLEGAL_DUMPING": "MUNICIPALITY"},
      "road_classes": {"primary": "DEPARTMENT_OF_ROADS"},
      "offices":      {"WARD_OFFICE": {"name_en": "Ward 5 Office", "name_ne": "वडा नं. ५ कार्यालय"}}
    }

An official always has the last word: see ``/incidents/{id}/responsible-office``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any

from app.domain.enums import IncidentCategory

WARD_OFFICE = "WARD_OFFICE"
MUNICIPALITY = "MUNICIPALITY"
DEPARTMENT_OF_ROADS = "DEPARTMENT_OF_ROADS"
WATER_UTILITY = "WATER_UTILITY"
ELECTRICITY_AUTHORITY = "ELECTRICITY_AUTHORITY"

DRAFT_NOTICE = (
    "Draft suggestion from a configurable table. It has not been checked with the office."
)


@dataclass(frozen=True)
class Office:
    key: str
    name_en: str
    name_ne: str


DEFAULT_OFFICES: Mapping[str, Office] = {
    office.key: office
    for office in (
        Office(WARD_OFFICE, "Ward Office", "वडा कार्यालय"),
        Office(MUNICIPALITY, "Municipal Office", "नगरपालिका कार्यालय"),
        Office(DEPARTMENT_OF_ROADS, "Department of Roads", "सडक विभाग"),
        Office(WATER_UTILITY, "Water Supply Utility", "खानेपानी संस्था"),
        Office(ELECTRICITY_AUTHORITY, "Nepal Electricity Authority", "नेपाल विद्युत प्राधिकरण"),
    )
}

#: Category -> office. UNCALIBRATED: a first guess, to be reviewed with each municipality.
DEFAULT_CATEGORY_OFFICES: Mapping[IncidentCategory, str] = {
    IncidentCategory.POTHOLE: MUNICIPALITY,
    IncidentCategory.ROAD_DAMAGE: MUNICIPALITY,
    IncidentCategory.SINKHOLE: MUNICIPALITY,
    IncidentCategory.ROAD_OBSTRUCTION: MUNICIPALITY,
    IncidentCategory.CONSTRUCTION_DISRUPTION: MUNICIPALITY,
    IncidentCategory.WATERLOGGING: MUNICIPALITY,
    IncidentCategory.FLOOD: MUNICIPALITY,
    IncidentCategory.LANDSLIDE: MUNICIPALITY,
    IncidentCategory.INFRASTRUCTURE_DAMAGE: MUNICIPALITY,
    IncidentCategory.GARBAGE: WARD_OFFICE,
    IncidentCategory.ILLEGAL_DUMPING: WARD_OFFICE,
    IncidentCategory.FALLEN_TREE: WARD_OFFICE,
    IncidentCategory.UTILITY_DISRUPTION: WARD_OFFICE,
    IncidentCategory.OTHER: WARD_OFFICE,
}

#: Road problems on these OSM road classes go to the national roads office instead.
DEFAULT_ROAD_CLASS_OFFICES: Mapping[str, str] = {
    "motorway": DEPARTMENT_OF_ROADS,
    "trunk": DEPARTMENT_OF_ROADS,
}
_ROAD_CATEGORIES = frozenset(
    {
        IncidentCategory.POTHOLE,
        IncidentCategory.ROAD_DAMAGE,
        IncidentCategory.SINKHOLE,
        IncidentCategory.ROAD_OBSTRUCTION,
        IncidentCategory.LANDSLIDE,
    }
)

#: A utility problem names its utility in the subtype. Matched in this order.
UTILITY_KEYWORDS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("water", "pipe", "leak", "sewer", "drain"), WATER_UTILITY),
    (("electric", "power", "pole", "wire", "transformer", "light"), ELECTRICITY_AUTHORITY),
)


@dataclass(frozen=True)
class OfficeTable:
    """The offices and rules in force for one municipality."""

    offices: Mapping[str, Office]
    categories: Mapping[IncidentCategory, str]
    road_classes: Mapping[str, str]

    def get(self, key: str | None) -> Office | None:
        return self.offices.get(key) if key else None


@dataclass(frozen=True)
class Suggestion:
    office: Office
    basis: str
    draft: bool = True


def office_table(municipality_configuration: Mapping[str, Any] | None = None) -> OfficeTable:
    """The defaults with the municipality's overrides applied. Bad overrides are ignored."""
    raw = (municipality_configuration or {}).get("responsible_offices")
    raw = raw if isinstance(raw, Mapping) else {}

    offices = dict(DEFAULT_OFFICES)
    names = raw.get("offices")
    for key, names_for_key in names.items() if isinstance(names, Mapping) else ():
        if key in offices and isinstance(names_for_key, Mapping):
            offices[key] = replace(
                offices[key],
                name_en=_text(names_for_key.get("name_en"), offices[key].name_en),
                name_ne=_text(names_for_key.get("name_ne"), offices[key].name_ne),
            )

    categories = dict(DEFAULT_CATEGORY_OFFICES)
    for name, key in _mapping(raw.get("categories")):
        if name in IncidentCategory.values() and key in offices:
            categories[IncidentCategory(name)] = key

    road_classes = dict(DEFAULT_ROAD_CLASS_OFFICES)
    for name, key in _mapping(raw.get("road_classes")):
        if key in offices:
            road_classes[name] = key
    return OfficeTable(offices, categories, road_classes)


def suggest_office(
    table: OfficeTable,
    *,
    category: IncidentCategory,
    subtype: str | None = None,
    road_class: str | None = None,
) -> Suggestion:
    """Pick an office and say why, so an official can judge the suggestion."""
    if category in _ROAD_CATEGORIES and road_class in table.road_classes:
        key = table.road_classes[road_class]
        return Suggestion(table.offices[key], f"{category.value} on a {road_class} road")
    if category is IncidentCategory.UTILITY_DISRUPTION and subtype:
        lowered = subtype.lower()
        for words, key in UTILITY_KEYWORDS:
            if any(word in lowered for word in words):
                return Suggestion(table.offices[key], f"Utility problem mentioning '{subtype}'")
    rule = table.categories.get(category)
    if rule is None or rule not in table.offices:
        # A category with no rule (a new one, or a bad override) goes to the municipality.
        return Suggestion(
            table.offices[MUNICIPALITY], f"No rule for {category.value}; the municipal office"
        )
    return Suggestion(table.offices[rule], f"Default for {category.value}")


_DEVANAGARI = str.maketrans("0123456789", "०१२३४५६७८९")


def ward_office(table: OfficeTable, ward_code: str) -> Office:
    """The ward office, named for the ward the incident is in (e.g. "Ward Office, ward 5")."""
    base = table.offices[WARD_OFFICE]
    return replace(
        base,
        name_en=f"{base.name_en}, ward {ward_code}",
        name_ne=f"{base.name_ne}, वडा नं. {ward_code.translate(_DEVANAGARI)}",
    )


def _text(value: Any, fallback: str) -> str:
    return value.strip() if isinstance(value, str) and value.strip() else fallback


def _mapping(value: Any) -> list[tuple[str, str]]:
    return list(value.items()) if isinstance(value, Mapping) else []
