"""The OSM-converted GeoJSON shape: admin_level, parent_municipality, Nepali names."""

from __future__ import annotations

from typing import Any

import pytest

from app.boundaries.loader import (
    BoundaryError,
    apply_corrections,
    clean,
    geojson_areas,
    keep_service_area,
    ward_name_ne,
)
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


def _two_municipalities() -> dict[str, Any]:
    return {
        "type": "FeatureCollection",
        "features": [
            _feature(
                {"name": "धुलिखेल", "name:ne": "दुधौली नगरपालिका", "admin_level": 7, "osm_id": 1},
                85.5,
                27.6,
                0.1,
            ),
            _feature(
                {"name": "Kirtipur", "name:ne": "कीर्तिपुर नगरपालिका", "admin_level": 7, "osm_id": 2},
                85.2,
                27.6,
                0.1,
            ),
            _feature(
                {"name": "Dhulikhel-01", "admin_level": 9, "ward": 1, "parent_municipality": "X"},
                85.51,
                27.61,
                0.01,
            ),
            _feature(
                {"name": "Kirtipur-01", "admin_level": 9, "ward": 1, "parent_municipality": "Y"},
                85.21,
                27.61,
                0.01,
            ),
        ],
    }


def test_corrections_fix_a_nepali_name_by_osm_id() -> None:
    areas = geojson_areas(_two_municipalities(), "test")
    done = apply_corrections(
        areas,
        {"municipalities": [{"osm_id": 1, "name": "Dhulikhel", "name_ne": "धुलिखेल नगरपालिका"}]},
    )
    dhulikhel = next(a for a in areas if a.source == "osm:relation/1")
    assert dhulikhel.name_ne == "धुलिखेल नगरपालिका" and dhulikhel.name == "Dhulikhel"
    assert "दुधौली नगरपालिका" not in dhulikhel.names
    assert len(done) == 1


def test_service_area_keeps_listed_municipalities_and_their_wards() -> None:
    areas = geojson_areas(_two_municipalities(), "test")
    kept, dropped = keep_service_area(areas, {"municipalities": [{"osm_id": 2}]})
    assert {a.name for a in kept} == {"Kirtipur", "Kirtipur-01"}
    assert len(dropped) == 1
    assert keep_service_area(areas, {})[0] == areas  # no file: everything stays


def test_a_self_crossing_outline_is_repaired() -> None:
    bowtie = {
        "type": "Feature",
        "properties": {"name": "Bow", "admin_level": 7},
        "geometry": {
            "type": "Polygon",
            "coordinates": [
                [[85.3, 27.7], [85.31, 27.71], [85.31, 27.7], [85.3, 27.71], [85.3, 27.7]]
            ],
        },
    }
    [area] = geojson_areas({"type": "FeatureCollection", "features": [bowtie]}, "test")
    assert area.geometry.is_valid and area.geometry.area > 0


def test_csv_cells_dont_start_formulas() -> None:
    from app.application.csv_safe import cell

    assert cell("=1+1") == "'=1+1" and cell("@SUM(A1)") == "'@SUM(A1)"
    assert cell("Ward 5") == "Ward 5" and cell(-3) == -3 and cell(None) == ""
