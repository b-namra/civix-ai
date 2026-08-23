# Kathmandu routing data pipeline

`scripts/build_kathmandu_routing_data.py` is the reproducible OpenStreetMap import path for the configured pilot bounds (`85.26, 27.65, 85.40, 27.75`). It downloads a drive graph, waterways, and critical facilities with OSMnx, then persists them in PostGIS.

## Run

```bash
pip install -e ".[routing-data]"
alembic upgrade head
python scripts/build_kathmandu_routing_data.py --dry-run
python scripts/build_kathmandu_routing_data.py
```

Bounds and network type can be overridden with `--west`, `--south`, `--east`, `--north`, and `--network-type`. The generated manifest is ignored by Git.

Nodes use stable OSM node IDs. Directed edges use `u-v-key`; physical closure identity uses `osm-way/{osmid}`. Roads, waterways, and facilities use upserts. Routing records include source, fetch time, import version, and source tags. Road speed records whether it came from OSM `maxspeed` or a configured class default.

The browser receives API GeoJSON, not the full graph. OpenStreetMap attribution must remain visible.

For production, stage and validate imports before atomically switching versions, and add locking, deletion/tombstone handling, and monitoring. OSM data quality varies, and an imported road is not evidence of flood passability.
