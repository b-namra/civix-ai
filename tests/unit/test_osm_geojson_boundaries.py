"""The OSM-converted GeoJSON shape: admin_level, parent_municipality, Nepali names."""

from __future__ import annotations

from typing import Any

import pytest

from app.boundaries.loader import BoundaryError, clean, geojson_areas, ward_name_ne
from app.boundaries.placement import in_service_box


def _square(x: float, y: float, size: float) -> list[list[list[float]]]:
    return [[[x, y], [x + size, y], [x + size, y + size], [x, y + size], [x, y]]]


def _feature(props: dict[str, Any], x: float, y: float, size: float) -> dict[str, Any]:
    return {
        "type": "Feature",
        "properties": props,
        "geometry": {"type": "Polygon", "coordinates": _square(x, y, size)},
    }


def _body() -> dict[str, Any]:
    return {
        "type": "FeatureCollection",
        "features": [
            # Named only in Nepali, with a zero-width joiner inside, as in OSM.
            _feature(
                {
                    "name": "दक्षि\u200dणकाली नगरपालिका",
                    "name:ne": "दक्षि\u200dणकाली नगरपालिका",
                    "admin_level": 7,
                    "osm_id": 12394674,
                },
                85.2,
                27.6,
                0.1,
            ),
            _feature(
                {
                    "name": "Dakshinkali-03",
                    "name:ne": None,
                    "admin_level": 9,
                    "osm_id": 1,
                    "ward": 3,
                    "parent_municipality": "Dakshinkali Municipality",
                },
                85.21,
                27.61,
                0.01,
            ),
        ],
    }


def test_admin_levels_become_kinds_and_wards_name_the_municipality_in_english() -> None:
    municipality, ward = geojson_areas(_body(), "test")
    assert (municipality.kind, ward.kind) == ("municipality", "ward")
    assert municipality.name == "Dakshinkali Municipality"  # from its ward
    assert municipality.name_ne == "दक्षिणकाली नगरपालिका"  # joiner removed
    assert "दक्षिणकाली नगरपालिका" in municipality.names
    assert municipality.source == "osm:relation/12394674"
    assert (ward.ward, ward.parent, ward.name_ne) == ("3", "Dakshinkali Municipality", None)


def test_other_admin_levels_are_refused() -> None:
    body = _body()
    body["features"][1]["properties"]["admin_level"] = 8
    with pytest.raises(BoundaryError, match="admin_level 7 or 9"):
        geojson_areas(body, "test")


def test_ward_nepali_name_is_built_from_the_municipality() -> None:
    assert ward_name_ne("काठमाडौँ महानगरपालिका", "24") == "काठमाडौँ महानगरपालिका वडा नं. २४"
    assert ward_name_ne(None, "3") is None


def test_clean_drops_invisible_characters() -> None:
    assert clean(" a\u200b  b\ufeff ") == "a b"
    assert clean("\u200d") is None


def test_service_box() -> None:
    box = (85.18, 27.57, 85.56, 27.83)
    assert in_service_box(85.3240, 27.7172, box)  # Kathmandu
    assert not in_service_box(83.9856, 28.2096, box)  # Pokhara
