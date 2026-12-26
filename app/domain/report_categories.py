"""One category set for citizens and the photo classifier, over the finer incident set.

``ReportCategory`` (six values, in the photo classifier's class order) is what a
citizen picks and what photo AI contract 2.0 predicts. ``IncidentCategory`` stays the
stored, finer set, so records written before this change keep their category and
stay readable; each of them maps to exactly one report category here.

A report sent with a report category is stored as that category's default
incident category (``DEFAULT_INCIDENT``). Old clients can still send incident
category names.
"""

from __future__ import annotations

from typing import Any

from app.domain.enums import IncidentCategory, ReportCategory

#: The photo classifier's class order in contract 2.0. Index i is class i.
PHOTO_CLASSES_V2: tuple[ReportCategory, ...] = tuple(ReportCategory)

#: Every stored incident category, and the report category it belongs to.
REPORT_CATEGORY: dict[IncidentCategory, ReportCategory] = {
    IncidentCategory.POTHOLE: ReportCategory.ROAD_DAMAGE,
    IncidentCategory.ROAD_DAMAGE: ReportCategory.ROAD_DAMAGE,
    IncidentCategory.SINKHOLE: ReportCategory.ROAD_DAMAGE,
    IncidentCategory.INFRASTRUCTURE_DAMAGE: ReportCategory.ROAD_DAMAGE,
    IncidentCategory.GARBAGE: ReportCategory.GARBAGE,
    IncidentCategory.ILLEGAL_DUMPING: ReportCategory.ILLEGAL_DUMPING,
    IncidentCategory.WATERLOGGING: ReportCategory.WATERLOGGING,
    IncidentCategory.FLOOD: ReportCategory.WATERLOGGING,
    IncidentCategory.ROAD_OBSTRUCTION: ReportCategory.OBSTRUCTION,
    IncidentCategory.FALLEN_TREE: ReportCategory.OBSTRUCTION,
    IncidentCategory.CONSTRUCTION_DISRUPTION: ReportCategory.OBSTRUCTION,
    IncidentCategory.LANDSLIDE: ReportCategory.OBSTRUCTION,
    IncidentCategory.UTILITY_DISRUPTION: ReportCategory.OTHER,
    IncidentCategory.OTHER: ReportCategory.OTHER,
}

#: What a new report in each report category is stored as.
DEFAULT_INCIDENT: dict[ReportCategory, IncidentCategory] = {
    ReportCategory.ROAD_DAMAGE: IncidentCategory.ROAD_DAMAGE,
    ReportCategory.GARBAGE: IncidentCategory.GARBAGE,
    ReportCategory.ILLEGAL_DUMPING: IncidentCategory.ILLEGAL_DUMPING,
    ReportCategory.WATERLOGGING: IncidentCategory.WATERLOGGING,
    ReportCategory.OBSTRUCTION: IncidentCategory.ROAD_OBSTRUCTION,
    ReportCategory.OTHER: IncidentCategory.OTHER,
}

#: Class names of earlier photo models, and of the final two-class damage model
#: (``pothole``, ``crack``), read as report categories.
LEGACY_PHOTO_LABELS: dict[str, ReportCategory] = {
    "pothole": ReportCategory.ROAD_DAMAGE,
    "crack": ReportCategory.ROAD_DAMAGE,
    "alligator_crack": ReportCategory.ROAD_DAMAGE,
    "longitudinal_crack": ReportCategory.ROAD_DAMAGE,
    "transverse_crack": ReportCategory.ROAD_DAMAGE,
    "d00": ReportCategory.ROAD_DAMAGE,  # RDD2022 codes
    "d10": ReportCategory.ROAD_DAMAGE,
    "d20": ReportCategory.ROAD_DAMAGE,
    "d40": ReportCategory.ROAD_DAMAGE,
    "flood": ReportCategory.WATERLOGGING,
    "fallen_tree": ReportCategory.OBSTRUCTION,
    "construction_material": ReportCategory.OBSTRUCTION,
    "debris": ReportCategory.OBSTRUCTION,
    "trash": ReportCategory.GARBAGE,
    "waste": ReportCategory.GARBAGE,
    "dumping": ReportCategory.ILLEGAL_DUMPING,
}


def report_category(category: IncidentCategory | str | None) -> ReportCategory | None:
    """The report category of a stored incident category (or its name)."""
    if category is None:
        return None
    try:
        return REPORT_CATEGORY[IncidentCategory(category)]
    except ValueError:
        return None


def _key(label: str) -> str:
    return label.strip().lower().replace(" ", "_").replace("-", "_")


def photo_category(label: str) -> ReportCategory | None:
    """A photo model's class name as a report category, or None if it means none."""
    key = _key(label)
    try:
        return ReportCategory(key)
    except ValueError:
        pass
    try:
        return report_category(IncidentCategory(key.upper()))
    except ValueError:
        return LEGACY_PHOTO_LABELS.get(key)


def incident_category(value: Any) -> Any:
    """Accept a report category or an incident category name; give the incident category.

    Used to read requests: ``"garbage"`` becomes ``GARBAGE``, ``"obstruction"`` becomes
    ``ROAD_OBSTRUCTION``, and old names such as ``"FALLEN_TREE"`` are kept as they are.
    Anything else is passed on unchanged, for the usual validation error.
    """
    if isinstance(value, ReportCategory):
        return DEFAULT_INCIDENT[value]
    if isinstance(value, str):
        try:
            return IncidentCategory(value)
        except ValueError:
            pass
        try:
            return DEFAULT_INCIDENT[ReportCategory(_key(value))]
        except ValueError:
            return value
    return value


__all__ = [
    "DEFAULT_INCIDENT",
    "LEGACY_PHOTO_LABELS",
    "PHOTO_CLASSES_V2",
    "REPORT_CATEGORY",
    "incident_category",
    "photo_category",
    "report_category",
]
