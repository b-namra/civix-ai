# Kathmandu Valley administrative boundaries

| File | Contents |
| --- | --- |
| `kathmandu_valley_municipalities.geojson` | 30 municipalities (`admin_level=7`) |
| `kathmandu_valley_wards.geojson` | 303 wards (`admin_level=9`) |

## Source

OpenStreetMap contributors, fetched through the Overpass API
(`https://overpass-api.de/api/interpreter`) on **2026-12-23**. The OSM data in the response
was current as of `2026-12-23T11:06:52Z`.

## Loading

```
python scripts/import_boundaries.py data/boundaries/kathmandu_valley_municipalities.geojson \
    data/boundaries/kathmandu_valley_wards.geojson
```

Give both files in one run. The importer also applies the two files beside them:

* **`service_area.json`**: the 18 municipalities of Kathmandu, Lalitpur and Bhaktapur
  districts, by OSM relation id. Only these and their wards are loaded (227 wards), and any
  other municipality boundary already in the database is unloaded: its wards are deleted,
  and the municipality too unless users, incidents, observations or road updates still
  refer to it (then only its boundary is cleared). Reports outside these 18 are refused as
  outside the service area. `--service-area none` loads everything in the files.
* **`corrections.json`**: fixes to OSM names, by OSM relation id. A ward with no Nepali
  name of its own is named after its municipality's corrected Nepali name
  ("धुलिखेल नगरपालिका वडा नं. १"). Today it holds one fix: OSM tags Dhulikhel
  (relation 12394199) as दुधौली नगरपालिका, which is Dudhauli, a different municipality.
  Dhulikhel is outside the service area, so the fix only applies with `--service-area none`.

To fix another name, add an entry with `osm_id` and `name_ne` (or `name`) and load again.
Better still, fix it in OpenStreetMap too, so the next extract is right.

## Licence and attribution

Open Database Licence (ODbL) 1.0: https://opendatacommons.org/licenses/odbl/1-0/

Show **© OpenStreetMap contributors** (https://www.openstreetmap.org/copyright) wherever these
boundaries are shown. If you adapt the data and publish the result, the adapted data stays under ODbL.

## Query

Run once, exactly as below. Overpass returns every relation that touches the bounding box
(south, west, north, east), so municipalities on the valley edge are included whole, while their
wards outside the box are not.

```
[out:json][timeout:240];
(
  relation["boundary"="administrative"]["admin_level"="7"](27.57,85.18,27.83,85.56);
  relation["boundary"="administrative"]["admin_level"="9"](27.57,85.18,27.83,85.56);
);
out geom;
```

Convert with `python scripts/build_boundaries.py overpass.json data/boundaries` (needs shapely).
Polygons are built from each relation's outer and inner ways, coordinates rounded to 6 decimals
(about 0.1 m), outer rings counter-clockwise (RFC 7946).

## Properties

`name`, `name:ne`, `admin_level` (7 or 9), `osm_id` (the relation id). Wards also have `ward`
(number, from OSM's `ward` tag) and `parent_municipality` (the municipality relation that lists
the ward as a `subarea`; English name where OSM has one). OSM has no `name:ne` on any ward, so it
is `null` there.

## Known gaps in this extract

* **Kathmandu Metropolitan City has 30 of its 32 wards.** Wards 24 and 25 are in OSM but their
  outlines do not close (a gap of about 160 m near 85.3098 E, 27.7070 N), so they are left out until
  OSM is fixed. Lalitpur (29), Bhaktapur (10) and every other municipality that lies wholly inside
  the box are complete.
* Municipalities that cross the box edge have only the wards inside it (for example Panchkhal 1 of
  13, Thaha 1 of 12, Belkotgadhi 3 of 13). Query a wider box if you need them.
* Some `name` values are Nepali and some are English, exactly as tagged in OSM.
