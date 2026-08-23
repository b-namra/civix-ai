# Civix AI

Urban civic intelligence platform — Phase 0A foundation.

Civix AI ingests heterogeneous observations about the urban environment,
correlates them into canonical incidents, derives an UrbanState view of critical
entities, and fuses external risk signals (weather, hydrology, hazards, traffic,
map context) with explicit, auditable provenance.

## Phase 0A scope

This repository currently contains the foundational layer:

* **Domain** — `Observation`, `Incident`, `IncidentEvent`, `UrbanState` and
  normalized external snapshot models, plus the core enumerations.
* **Provider abstraction** — abstract base classes for weather, hydrology,
  hazard, map-context and traffic providers (no concrete implementations yet).
* **Infrastructure** — async SQLAlchemy + PostGIS engine, session factory and
  Alembic migrations.
* **API skeleton** — FastAPI app with `/health` and read-only incident /
  observation endpoints.

See [`docs/architecture-phase-0a.md`](docs/architecture-phase-0a.md) for the
full architecture.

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

## Tests & quality

```bash
python -m pytest tests/ -v
python -m ruff check app/ tests/
python -m mypy app/
```
