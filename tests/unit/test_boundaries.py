"""Assembling administrative relations into polygons, and reading ward numbers."""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import pytest

from app.boundaries.loader import BoundaryError, read, ward_number

# A municipality square (two ways meeting at the corners) with a hole, and one ward
# inside it. Coordinates are made up, near the valley.
OSM = """<?xml version="1.0" encoding="UTF-8"?>
<osm version="0.6">
  <node id="1" lat="27.70" lon="85.30"/><node id="2" lat="27.70" lon="85.32"/>
  <node id="3" lat="27.72" lon="85.32"/><node id="4" lat="27.72" lon="85.30"/>
  <node id="5" lat="27.705" lon="85.305"/><node id="6" lat="27.705" lon="85.306"/>
  <node id="7" lat="27.706" lon="85.306"/>
  <node id="11" lat="27.71" lon="85.31"/><node id="12" lat="27.71" lon="85.315"/>
  <node id="13" lat="27.715" lon="85.315"/><node id="14" lat="27.715" lon="85.31"/>
  <way id="100"><nd ref="1"/><nd ref="2"/><nd ref="3"/></way>
  <way id="101"><nd ref="3"/><nd ref="4"/><nd ref="1"/></way>
  <way id="102"><nd ref="5"/><nd ref="6"/><nd ref="7"/><nd ref="5"/></way>
  <way id="110"><nd ref="11"/><nd ref="12"/><nd ref="13"/><nd ref="14"/><nd ref="11"/></way>
  <relation id="900">
    <member type="way" ref="100" role="outer"/><member type="way" ref="101" role="outer"/>
    <member type="way" ref="102" role="inner"/>
    <tag k="boundary" v="administrative"/><tag k="admin_level" v="7"/>
    <tag k="name" v="काठमाडौं महानगरपालिका"/><tag k="name:en" v="Kathmandu Metropolitan City"/>
  </relation>
  <relation id="901">
    <member type="way" ref="110" role="outer"/>
    <tag k="boundary" v="administrative"/><tag k="admin_level" v="9"/>
    <tag k="name" v="Kathmandu-05"/>
  </relation>
  <relation id="902">
    <member type="way" ref="110" role="outer"/>
    <tag k="boundary" v="administrative"/><tag k="admin_level" v="6"/><tag k="name" v="District"/>
  </relation>
</osm>
"""


def test_osm_relations_become_polygons_with_holes(tmp_path: Path) -> None:
    path = tmp_path / "admin.osm.gz"
    path.write_bytes(gzip.compress(OSM.encode()))
    areas = read(path)
    assert [(a.kind, a.name) for a in areas] == [
        ("municipality", "Kathmandu Metropolitan City"),
        ("ward", "Kathmandu-05"),
    ]  # the district (level 6) is left out
    city, ward = areas
    assert city.geometry.area == pytest.approx(0.02 * 0.02 - 0.5 * 0.001 * 0.001)
    assert "काठमाडौं महानगरपालिका" in city.names
    assert ward.ward == "5" and city.geometry.covers(ward.geometry.representative_point())


def test_a_relation_with_missing_ways_says_so(tmp_path: Path) -> None:
    path = tmp_path / "broken.osm"
    path.write_text(OSM.replace('<way id="101">', '<way id="999">'))
    with pytest.raises(BoundaryError, match="missing from the file"):
        read(path)


def test_geojson_wards_name_their_municipality(tmp_path: Path) -> None:
    square = [[[85.3, 27.7], [85.31, 27.7], [85.31, 27.71], [85.3, 27.71], [85.3, 27.7]]]
    path = tmp_path / "wards.geojson"
    path.write_text(
        json.dumps(
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "properties": {"kind": "ward", "name": "Ward 3", "municipality": "LMC"},
                        "geometry": {"type": "Polygon", "coordinates": square},
                    }
                ],
            }
        )
    )
    [ward] = read(path)
    assert (ward.kind, ward.ward, ward.parent) == ("ward", "3", "LMC")
    with pytest.raises(BoundaryError, match="kind"):
        path.write_text(json.dumps({"features": [{"properties": {"name": "x"}, "geometry": {}}]}))
        read(path)


@pytest.mark.parametrize(
    ("text", "number"),
    [("5", "5"), ("Ward No. 05", "5"), ("Kathmandu-12", "12"), ("वडा नं. ५", "5"), ("", None)],
)
def test_ward_numbers(text: str, number: str | None) -> None:
    assert ward_number(text) == number
