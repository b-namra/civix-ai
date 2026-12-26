# Kathmandu routing data pipeline

`scripts/build_kathmandu_routing_data.py` imports the Kathmandu Valley street network from an OpenStreetMap XML extract into PostGIS. It uses only the Python standard library to read OSM, so no OSMnx install is needed.

## Run

```bash
uv sync --locked          # installs the exact versions in uv.lock
uv run alembic upgrade head

# From a file you already have (.osm or .osm.gz):
uv run python scripts/build_kathmandu_routing_data.py --osm-file /path/to/kathmandu-valley.osm.gz

# Or download it from Overpass first:
uv run python scripts/build_kathmandu_routing_data.py --download data/generated/kathmandu-valley.osm.gz

# Check the numbers without writing to the database:
uv run python scripts/build_kathmandu_routing_data.py --osm-file /path/to/kathmandu-valley.osm.gz --dry-run
```

The valley bounds default to west 85.18, south 27.57, east 85.56, north 27.83 (`routing_import_bounds` in config) and can be overridden with `--west`, `--south`, `--east` and `--north`. The Overpass query uses OSM's (south, west, north, east) order. A manifest with counts and the import version is written to `data/generated/`, which Git ignores. Never commit the map file itself.

## What gets imported

Every routable `highway` way, including residential streets, service roads, gallis, footways, paths and steps, split into stretches between junctions. Each stretch records access for car, motorbike and walking (`yes`, `no` or `unknown`) and estimated speeds; see `docs/routing-architecture.md`. Waterways and critical facilities in the same extract are imported too. Every record keeps `© OpenStreetMap contributors (ODbL)` attribution, and the attribution stays visible on the map.

## Safe re-imports

The whole import runs in one transaction under an advisory lock:

1. Routing junctions and edges are replaced in 5,000-row batches.
2. `road_segments`, waterways and facilities are upserted by ID, so a stretch keeps its row ID across imports, and rows this importer wrote earlier that are missing from the new extract are deleted.
3. A `routing_imports` row records the version, OSM date and counts.

If anything fails, the transaction rolls back and the previous map is untouched. A running API picks up a new import within a minute.

## Checking an import

```bash
uv run --with matplotlib python scripts/kathmandu_routing_report.py --plot
```

This prints the network size and connectivity, times five sample trips for each vehicle, closes one stretch on the Kalanki to Thapathali route to show the detour, and with `--plot` draws PNG maps (matplotlib isn't a project dependency, hence `--with matplotlib`). The trip end points are approximate neighbourhood points.

OSM data quality varies, and an imported road is not evidence that it is passable.
