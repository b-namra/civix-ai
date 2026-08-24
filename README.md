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
* server-side RBAC behind a trusted OIDC identity-proxy boundary;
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

```bash
pip install .
cp .env.example .env   # adjust DATABASE_URL / credentials
alembic upgrade head
uvicorn app.api.main:app --reload
```

Or with Docker:

```bash
docker compose up --build
```

## Frontend

The production-oriented Next.js command-center interface lives in [`frontend/`](frontend/README.md). It runs in a typed Kathmandu demo mode by default and can switch to the existing FastAPI incident endpoints through environment configuration.

The `/route` workspace compares fastest and safest paths, visualizes nowcast frames and road risk, demonstrates impact-aware rerouting, accepts pending road-condition evidence, and simulates navigation along calculated geometry. Bundled routing and flood values are visibly labelled simulated/modelled.

See [`docs/routing-architecture.md`](docs/routing-architecture.md), [`docs/flood-risk-model.md`](docs/flood-risk-model.md), and [`docs/kathmandu-data-pipeline.md`](docs/kathmandu-data-pipeline.md).

## Tests & quality

```bash
python -m pytest tests/ -v
python -m ruff check app/ tests/
python -m mypy app/
```
