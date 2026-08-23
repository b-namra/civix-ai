"""GIS configuration for the Civix platform (Phase 1).

Centralizes pilot area bounds, OSM source URLs and controlled vocabularies used
by the GIS intelligence layer. Values are intentionally simple constants so
that they can be overridden via environment variables in future phases without
changing consumer code.
"""

from __future__ import annotations

PILOT_AREA_BOUNDS: dict[str, float] = {
    "min_lat": 27.65,
    "max_lat": 27.75,
    "min_lon": 85.25,
    "max_lon": 85.40,
}

PILOT_AREA_CENTER: dict[str, float] = {
    "lat": 27.70,
    "lon": 85.325,
}

OSM_GEOFABRIK_URL: str = "https://download.geofabrik.de/asia/nepal-latest.osm.pbf"

OSM_OVERPASS_BBOX_URL: str = (
    "https://overpass-api.de/api/map?bbox=85.25,27.65,85.40,27.75"
)

ROAD_CLASSES: list[str] = [
    "motorway",
    "trunk",
    "primary",
    "secondary",
    "tertiary",
    "residential",
    "service",
    "footway",
    "other",
]

FACILITY_TYPES: list[str] = [
    "hospital",
    "school",
    "government",
    "public_service",
    "other",
]

BOUNDARY_TYPES: list[str] = [
    "ward",
    "municipality",
    "district",
]

__all__ = [
    "PILOT_AREA_BOUNDS",
    "PILOT_AREA_CENTER",
    "OSM_GEOFABRIK_URL",
    "OSM_OVERPASS_BBOX_URL",
    "ROAD_CLASSES",
    "FACILITY_TYPES",
    "BOUNDARY_TYPES",
]
