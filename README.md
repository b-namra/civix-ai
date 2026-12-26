# Civix AI

Research-grade urban civic intelligence platform for Nepal.

Civix AI ingests heterogeneous observations about the urban environment,
correlates them into canonical incidents, derives an UrbanState view of critical
entities, and fuses external risk signals (weather, hydrology, hazards, traffic,
map context) with explicit, auditable provenance.

## Canonical backend core

The repository now contains:

* distinct source `Observation` and persistent fused `Incident` models;
* normalized media, review, visibility, alert, road/routing, notification,
  provider-health, heatmap, outbox, snapshot, and audit records;
* consequence-aware review, explainable fusion, rule-based scoring, staleness,
  and publication safety gates;
* server-side RBAC behind one password login (officials, citizens and the mobile app share it);
* private/public API separation and privacy-processed media rules;
* Open-Meteo, published BIPAD alert, PostGIS/OSM context, and flood-routing
  adapters with provenance;
* Redis/Celery and MinIO local infrastructure; and
* Nepal dataset/DVC scaffolding with split-leakage validation.

Start with [`docs/civix-system-architecture.md`](docs/civix-system-architecture.md).

## Tech stack

Python 3.11 · FastAPI · SQLAlchemy (async) · Alembic · PostGIS · Pydantic ·
pytest · httpx.

## Quick start

Install with the locked versions in `uv.lock` (needs [uv](https://docs.astral.sh/uv/)):

```bash
uv sync --locked
cp .env.example .env   # adjust DATABASE_URL / credentials
uv run alembic upgrade head
uv run python scripts/build_kathmandu_routing_data.py --osm-file /path/to/kathmandu-valley.osm.gz
uv run python scripts/run_api.py --reload   # the same on Windows, macOS and Linux
```

Or with Docker:

```bash
docker compose up --build
```

## Frontend

The production-oriented Next.js command-center interface lives in [`frontend/`](frontend/README.md). It runs in a typed Kathmandu demo mode by default and can switch to the existing FastAPI incident endpoints through environment configuration.

The `/route` page is a phone-first map on the real Kathmandu Valley street network imported from OpenStreetMap: search "Where to?", choose motorbike, car or walking, preview the route and follow turn-by-turn directions. It uses self-hosted Protomaps vector tiles and our own place search; see [`docs/map-experience.md`](docs/map-experience.md) for installing the tile file and importing places (`scripts/import_places.py`). Import the map first with `scripts/build_kathmandu_routing_data.py` (see [`docs/kathmandu-data-pipeline.md`](docs/kathmandu-data-pipeline.md)); without one the API says so instead of showing demo data. There is no hazard data in live mode yet. The older simulated flood-routing demo is still available with `ROUTING_DEMO_MODE=true` on the API and `NEXT_PUBLIC_CIVIX_DATA_MODE=demo` in the frontend, and is labelled simulated.

Municipal staff sign in at `/official` to close roads, restrict vehicles, mark one-way or slow stretches, plan closures ahead, and edit, extend or end them. Open trips on `/route` are warned within about a second when a road ahead closes, and can take the new route or keep theirs. There is no public sign-up; on a laptop, make a test official with:

```bash
ALLOW_DEV_OFFICIALS=true uv run python scripts/create_dev_official.py --username ktm-operator
```

See [`docs/routing-architecture.md`](docs/routing-architecture.md), [`docs/flood-risk-model.md`](docs/flood-risk-model.md), and [`docs/kathmandu-data-pipeline.md`](docs/kathmandu-data-pipeline.md).

## Tests & quality

```bash
python -m pytest tests/ -v
python -m ruff check app/ tests/
python -m mypy app/
```
