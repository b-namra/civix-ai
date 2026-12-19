"""Reading searchable places from a small OSM XML extract."""

# ruff: noqa: E501  (the OSM XML fixture is easier to read with one element per line)

from __future__ import annotations

import io

from app.places.osm_places import classify, normalise, parse_places

XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<osm version="0.6">
  <meta osm_base="2026-12-17T16:37:28Z"/>
  <node id="1" lat="27.6900" lon="85.3100"/>
  <node id="2" lat="27.6900" lon="85.3110"/>
  <node id="3" lat="27.6900" lon="85.3120"/>
  <node id="4" lat="27.7000" lon="85.3300"/>
  <node id="5" lat="27.7000" lon="85.3310"/>
  <node id="6" lat="27.6950" lon="85.3150">
    <tag k="junction" v="yes"/><tag k="name" v="Maitighar"/><tag k="name:ne" v="&#x92E;&#x93E;&#x907;&#x924;&#x940;&#x918;&#x930;"/>
  </node>
  <node id="7" lat="27.6960" lon="85.3160"><tag k="highway" v="crossing"/></node>
  <node id="8" lat="27.7050" lon="85.3140"><tag k="name" v="Gairigaun Stop"/></node>
  <node id="9" lat="27.9000" lon="85.9000"><tag k="amenity" v="hospital"/><tag k="name" v="Far Away"/></node>
  <node id="10" lat="27.7010" lon="85.3200"/>
  <node id="11" lat="27.7010" lon="85.3210"/>
  <node id="12" lat="27.7020" lon="85.3210"/>
  <way id="100"><nd ref="1"/><nd ref="2"/><tag k="highway" v="primary"/><tag k="name" v="Thapathali Road"/></way>
  <way id="101"><nd ref="2"/><nd ref="3"/><tag k="highway" v="primary"/><tag k="name" v="Thapathali Road"/></way>
  <way id="102"><nd ref="4"/><nd ref="5"/><tag k="highway" v="residential"/><tag k="name" v="Thapathali Road"/></way>
  <way id="103"><nd ref="1"/><nd ref="3"/><tag k="highway" v="residential"/></way>
  <way id="104"><nd ref="10"/><nd ref="11"/><nd ref="12"/><nd ref="10"/><tag k="building" v="yes"/></way>
  <relation id="200"><member type="way" ref="104" role="outer"/>
    <tag k="type" v="multipolygon"/><tag k="amenity" v="hospital"/><tag k="name" v="Bir Hospital"/>
    <tag k="name:ne" v="&#x935;&#x940;&#x930; &#x905;&#x938;&#x94D;&#x92A;&#x924;&#x93E;&#x932;"/>
  </relation>
</osm>
"""

BOX = (85.18, 27.57, 85.56, 27.83)


def _parse():  # type: ignore[no-untyped-def]
    return parse_places(io.BytesIO(XML), BOX)


def test_named_objects_only_and_inside_the_box() -> None:
    names = {p.name for p in _parse().places}
    assert names == {"Maitighar", "Gairigaun Stop", "Thapathali Road", "Bir Hospital"}


def test_touching_pieces_of_a_road_are_one_result_but_separate_roads_stay_two() -> None:
    roads = [p for p in _parse().places if p.kind == "road"]
    assert len(roads) == 2
    main = next(r for r in roads if r.label == "Main road")
    assert main.osm_ref == "w100"
    assert 85.31 <= main.lon <= 85.312


def test_nepali_and_english_names_are_both_searchable() -> None:
    junction = next(p for p in _parse().places if p.name == "Maitighar")
    assert junction.kind == "junction"
    assert junction.name_ne == "\u092e\u093e\u0907\u0924\u0940\u0918\u0930"
    assert "maitighar" in junction.search_text and junction.name_ne in junction.search_text


def test_a_hospital_mapped_as_an_area_sits_at_its_centre() -> None:
    hospital = next(p for p in _parse().places if p.name == "Bir Hospital")
    assert (hospital.kind, hospital.osm_ref) == ("hospital", "r200")
    assert abs(hospital.lat - 27.70125) < 1e-6


def test_classify_and_normalise() -> None:
    assert classify({"amenity": "school", "name": "x"}) == ("school", "School", 5)
    assert classify({"highway": "crossing"}) is None
    assert classify({"building": "yes", "name": "A house"}) is None
    assert normalise("  Kalanki   CHOWK ") == "kalanki chowk"
