"""Phase 1 GIS context architecture documentation.

1. Pilot geography
2. OSM ingestion process and tools
3. PostGIS schema for geographic entities
4. Spatial queries used
5. Critical facilities representation
6. Feature contracts
7. Limitations
8. Kathmandu-wide scaling
9. Future extension points
"""

# Phase 1 GIS Context Architecture

## 1. Pilot Geography

The Phase 1 pilot area covers the **Kathmandu Valley** with the following approximate bounds:

- **Latitude**: 27.65°N to 27.75°N
- **Longitude**: 85.25°E to 85.40°E
- **Center**: 27.70°N, 85.325°E

These bounds are configured in `app/infrastructure/gis_config.py` as `PILOT_AREA_BOUNDS` and `PILOT_AREA_CENTER`.

## 2. OSM Ingestion Process and Tools

### Data Sources

The primary data source is OpenStreetMap (OSM). The `scripts/import_osm.py` script downloads data using:

1. **Overpass API** (preferred for pilot area): `https://overpass-api.de/api/map?bbox=85.25,27.65,85.40,27.75`
   - Returns OSM XML for the exact bounding box
   - Lightweight and targeted

2. **Geofabrik** (fallback for larger extracts): `https://download.geofabrik.de/asia/nepal-latest.osm.pbf`
   - Full country extract; requires post-import filtering by bounds

### Import Workflow

```
┌─────────────────┐     ┌──────────────────┐     ┌───────────────────┐
│ Overpass /      │────▶│ XML Parser       │────▶│ PostgreSQL /      │
│ Geofabrik       │     │ (ElementTree)    │     │ PostGIS Bulk Load │
└─────────────────┘     └──────────────────┘     └───────────────────┘
                                                        │
                         ┌──────────────────────────────┘
                         │
                    ┌────▼─────┐
                    │ GiST     │
                    │ Indexes  │
                    └──────────┘
```

### Extracted Features

- **Road segments**: Ways tagged with `highway=*`
- **Administrative boundaries**: Relations tagged with `boundary=administrative`
- **Critical facilities**: Nodes tagged with `amenity=hospital|school|government|...`
- **Points of interest**: Nodes tagged with `tourism`, `shop`, `amenity` (non-critical)

### Idempotency

All import operations use `ON CONFLICT DO NOTHING` keyed on `osm_id`, making the script safe to re-run without creating duplicates.

## 3. PostGIS Schema for Geographic Entities

### road_segments

| Column | Type | Notes |
|--------|------|-------|
| id | UUID | Primary key |
| osm_id | VARCHAR(64) | Unique OSM way identifier |
| name | VARCHAR(255) | Road name |
| road_class | VARCHAR(64) | motorway, trunk, primary, secondary, tertiary, residential, service, footway, other |
| geometry | GEOMETRY(LINESTRING, 4326) | PostGIS linestring |
| metadata | JSONB | OSM tags |
| created_at | TIMESTAMPTZ | Auto-set |
| updated_at | TIMESTAMPTZ | Auto-updated |

### administrative_boundaries

| Column | Type | Notes |
|--------|------|-------|
| id | UUID | Primary key |
| osm_id | VARCHAR(64) | Unique OSM relation identifier |
| name | VARCHAR(255) | Boundary name |
| boundary_type | VARCHAR(64) | ward, municipality, district |
| admin_level | INTEGER | OSM admin level |
| parent_id | UUID | Self-referencing FK |
| geometry | GEOMETRY(POLYGON, 4326) | PostGIS polygon |
| metadata | JSONB | OSM tags |
| created_at | TIMESTAMPTZ | Auto-set |
| updated_at | TIMESTAMPTZ | Auto-updated |

### critical_facilities

| Column | Type | Notes |
|--------|------|-------|
| id | UUID | Primary key |
| osm_id | VARCHAR(64) | Unique OSM node identifier |
| name | VARCHAR(255) | Facility name |
| facility_type | VARCHAR(64) | hospital, school, government, public_service, other |
| geometry | GEOMETRY(POINT, 4326) | PostGIS point |
| metadata | JSONB | OSM tags |
| created_at | TIMESTAMPTZ | Auto-set |
| updated_at | TIMESTAMPTZ | Auto-updated |

### points_of_interest

| Column | Type | Notes |
|--------|------|-------|
| id | UUID | Primary key |
| osm_id | VARCHAR(64) | Unique OSM node identifier |
| name | VARCHAR(255) | POI name |
| poi_type | VARCHAR(64) | tourism, shop, food, service, other |
| geometry | GEOMETRY(POINT, 4326) | PostGIS point |
| metadata | JSONB | OSM tags |
| created_at | TIMESTAMPTZ | Auto-set |
| updated_at | TIMESTAMPTZ | Auto-updated |

### gis_context_snapshots

| Column | Type | Notes |
|--------|------|-------|
| id | UUID | Primary key |
| incident_id | UUID | FK to incidents.id |
| ward_id | VARCHAR(64) | Matched ward name |
| road_class | VARCHAR(64) | Nearest road class |
| hospital_distance_m | FLOAT | Distance to nearest hospital |
| school_distance_m | FLOAT | Distance to nearest school |
| critical_facility_count_500m | INTEGER | Critical facilities in 500m |
| historical_incident_count_100m_12m | INTEGER | Incidents in 100m last 12 months |
| facility_count_500m | INTEGER | Total facilities in 500m |
| computed_at | TIMESTAMPTZ | When features were computed |
| dataset_version | VARCHAR(255) | OSM import version |
| created_at | TIMESTAMPTZ | Auto-set |

## 4. Spatial Queries Used

All spatial queries use PostGIS functions and run **entirely in the database**:

| Query | PostGIS Function | Purpose |
|-------|-----------------|---------|
| Nearest road | `<->` operator with geography | Fast nearest-neighbor search |
| Facility distance | `ST_Distance(geom, point::geography)` | Haversine distance in metres |
| Facility proximity | `ST_DWithin(geom, point::geography, radius)` | Radius search |
| Ward lookup | `ST_Contains(geom, point)` | Point-in-polygon test |
| Incident proximity | `ST_DWithin(location, point::geography, 100)` | Historical incident count |

No large geometry sets are fetched into Python.

## 5. Critical Facilities Representation

Critical facilities are categorized using OSM tags mapped to Civix taxonomy:

| OSM Tag | Civix `facility_type` |
|---------|----------------------|
| `amenity=hospital` | `hospital` |
| `amenity=school` | `school` |
| `amenity=university` | `school` |
| `amenity=college` | `school` |
| `amenity=government` | `government` |
| `amenity=police` | `government` |
| `amenity=fire_station` | `government` |
| `amenity=townhall` | `government` |
| `amenity=public_building` | `public_service` |
| `amenity=library` | `public_service` |
| `amenity=community_centre` | `public_service` |

## 6. Feature Contracts

| Feature | Type | Description |
|---------|------|-------------|
| `ward_id` | str \| None | Name of the administrative ward containing the point |
| `road_class` | str \| None | OSM highway class of the nearest road segment |
| `hospital_distance_m` | float \| None | Distance to nearest hospital in metres |
| `school_distance_m` | float \| None | Distance to nearest school in metres |
| `critical_facility_count_500m` | int | Count of critical facilities within 500m |
| `historical_incident_count_100m_12m` | int | Count of incidents within 100m in last 12 months |
| `facility_count_500m` | int | Total count of POIs + critical facilities within 500m |

**No priority weights or scores are assigned** — these are pure context features for downstream models.

## 7. Limitations

1. **OSM data quality**: Kathmandu Valley OSM coverage is good but not exhaustive. Some minor roads and informal facilities may be missing.
2. **Polygon reconstruction**: The simple XML parser does not perfectly handle complex multipolygon boundaries. Complex inner rings and holes may not be reconstructed correctly.
3. **Road segment length**: Nearest-road queries use the closest point on a LineString, not the road network distance (travel distance).
4. **Static context**: Context is computed at enrichment time. Real-time road closures or facility changes are not reflected.
5. **No traffic integration**: Phase 1 does not include real-time traffic data.

## 8. Kathmandu-Wide Scaling

To scale beyond the pilot area:

1. Replace `PILOT_AREA_BOUNDS` with a city-wide bounding box
2. Download the full Nepal extract from Geofabrik and filter by bounds during import
3. Add tile-based indexing if the road network exceeds ~100k segments
4. Consider using `osmium-tool` for efficient large-file processing
5. Add materialized views for pre-computed ward-level aggregations

## 9. Future Extension Points

1. **Scoring layer**: `ContextFeatures` → `PriorityScore` via a trained ML model
2. **Dynamic updates**: Delta OSM imports to keep GIS data fresh
3. **Network routing**: Integrate pgRouting for travel-distance queries instead of straight-line distance
4. **Additional feature types**: Flood zones, landslide susceptibility, population density
5. **Real-time feeds**: Traffic camera integration, IoT sensor locations

## Mermaid Diagram

```mermaid
flowchart LR
    A[OSM Source] --> B[import_osm.py]
    B --> C[PostGIS Tables]
    C --> D[PostgisMapContextProvider]
    C --> E[extract_context_features]
    E --> F[GISContextSnapshot]
    G[Incident] --> H[enrich_incident_context]
    H --> E
    H --> F
    I[API Client] --> J[GET /api/v1/gis/context]
    I --> K[POST /api/v1/incidents/{id}/enrich]
    I --> L[GET /api/v1/incidents/{id}/context]
    J --> E
    K --> H
    L --> F
```
