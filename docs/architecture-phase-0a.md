# Civix AI — Phase 0A Architecture

> Foundational domain, persistence, provider abstraction and API skeleton for an
> urban civic intelligence platform.

## 1. System purpose

Civix AI ingests heterogeneous observations about the urban environment
(citizen reports, municipal officers, cameras, sensors, government/weather/
hydrology APIs), deduplicates and correlates them into canonical **incidents**,
derives a continuously-updated **UrbanState** view of critical entities, and
fuses external risk signals (weather, hydrology, hazards, traffic, map context)
with explicit, auditable **provenance**.

Phase 0A establishes the contract-bearing foundation: the domain model, the
PostGIS-backed persistence layer, the provider abstraction, the provenance model
and a read-only API skeleton — without yet implementing concrete providers or
scoring/aggregation logic.

## 2. Domain concepts

| Concept | Meaning |
| --- | --- |
| **Observation** | A single immutable raw signal from one source (citizen, sensor, API, …). |
| **Incident** | A deduplicated, canonical real-world civic event aggregating observations. |
| **IncidentEvent** | An append-only lifecycle record describing a state transition. |
| **UrbanState** | A derived, point-in-time condition of an urban entity (road, facility, …). |
| **Snapshot / HazardObservation** | Normalized, point-in-time external data with provenance. |

## 3. Observation vs Incident distinction

Observations are **low-level, source-centric facts**. They are intentionally
immutable once stored and carry rich provenance (source type, confidence, raw
payload, freshness). Many observations may refer to the same underlying
situation.

Incidents are **high-level, situation-centric truths**. An incident is created by
correlating one or more observations that refer to the same real-world event. It
has a canonical category, a stable location, a lifecycle status and scoring
fields (severity / impact / priority / confidence) that are populated by later
phases. The `observations.incident_id` foreign key is nullable because an
observation may exist before it is correlated into an incident.

```
Observation (many)  ──►  Incident (one)
```

## 4. UrbanState concept

UrbanState is a *derived* projection: it summarizes, for a given urban entity
(identified by `entity_id` + `entity_type` and a point location), the current
accessibility state, active incident count, disruption and hazard scores, and the
freshness of the inputs used. It is the read-optimized surface that downstream
consumers (dashboards, routing, alerting) query instead of recomputing from raw
observations and incidents.

## 5. Database entities

All entities use:

* **PostGIS** `Geometry(POINT, srid=4326)` for location (WGS84),
* **JSONB** for every semi-structured attribute,
* timezone-aware UTC `DateTime(timezone=True)` columns.

| Table | Purpose |
| --- | --- |
| `observations` | Raw signals; FK `incident_id` → `incidents`. |
| `incidents` | Canonical events; location, status, scores, counts. |
| `incident_events` | Append-only lifecycle history (FK `incident_id`). |
| `urban_states` | Derived entity condition. |
| `weather_snapshots` | Normalized weather observations/forecasts. |
| `hydrology_snapshots` | Normalized hydrology station readings. |
| `hazard_observations` | Normalized external hazard reports. |

GiST indexes are created on every geometry column for spatial lookups.

## 6. Provider abstraction

Providers are defined as **abstract base classes** in `app/providers/base.py`
using `abc`. Concrete implementations are intentionally **not** part of Phase 0A.

* `BaseProvider.health()` — common availability probe.
* `WeatherProvider` — current conditions + forecast.
* `HydrologyProvider` — station metadata, latest/recent levels.
* `HazardProvider` — active hazards for an area.
* `MapContextProvider` — road context + nearby critical facilities.
* `TrafficProvider` — real-time traffic state.

Providers communicate using plain `GeoPoint` coordinates and `dict` payloads, so
the core domain never depends on any provider SDK.

## 7. Provenance model

Provenance is first-class. Every Observation stores:

* `source_type`, `source_provider_id` — who produced it,
* `model_confidence`, `source_confidence` — dual confidence signals,
* `raw_payload` (JSONB) — verbatim upstream data,
* `provenance` (JSONB) — attribution / lineage metadata,
* `freshness_metadata` (JSONB) — staleness / latency signals.

External feeds (weather, hydrology, hazards) are stored as **normalized
snapshots** carrying `provider`, `upstream_source`, observed/fetched timestamps,
`raw_payload`, `confidence` and `freshness`. This keeps provider-specific fields
out of the core domain while preserving full traceability.

## 8. Future extension points

* **Correlation service** — link observations → incidents (currently FK only).
* **Scoring engine** — populate severity/impact/priority/confidence.
* **UrbanState computation** — derive entity states from incidents + snapshots.
* **Concrete providers** — implement the abstractions for real data sources.
* **Write APIs** — ingestion endpoints for observations and external snapshots.
* **Event streaming** — publish `IncidentEvent`s for downstream consumers.

## 9. Intentionally deferred features

* Concrete provider implementations and their SDK integrations.
* Observation→incident correlation / deduplication algorithms.
* Automated scoring, prioritization and assignment logic.
* Write/ingestion endpoints and authentication/authorization.
* Real-time streaming, notifications and dashboards.
* Multi-tenant / multi-city partitioning.

## 10. Known tradeoffs

* **Append-only history** (`incident_events`) favors auditability over storage
  efficiency; later phases may add compaction.
* **Nullable `incident_id`** on observations allows pre-correlation ingestion but
  requires correlation logic later.
* **JSONB raw payloads** preserve fidelity at the cost of queryability; structured
  fields are projected out where they matter.
* **Snapshot normalization** duplicates some upstream data to guarantee
  provenance; storage growth is accepted for traceability.
* **Phase 0A API is read-only**; ingestion is deferred to keep the foundation
  stable.

## Architecture diagram

```mermaid
flowchart TB
    subgraph External["External providers (Phase 0A: interfaces only)"]
        W[WeatherProvider]
        H[HydrologyProvider]
        HA[HazardProvider]
        M[MapContextProvider]
        T[TrafficProvider]
    end

    subgraph Domain["Domain layer (app/domain)"]
        OBS[Observation]
        INC[Incident]
        EVT[IncidentEvent]
        US[UrbanState]
        SS[Weather / Hydrology / Hazard snapshots]
    end

    subgraph App["Application layer"]
        REP[Repositories + Schemas]
    end

    subgraph Infra["Infrastructure layer"]
        DB[(PostGIS / Async SQLAlchemy)]
    end

    subgraph API["API layer"]
        R[FastAPI routes]
    end

    W --> SS
    H --> SS
    HA --> SS
    OBS --> INC
    INC --> EVT
    OBS --> US
    INC --> US

    Domain --> DB
    REP --> Domain
    REP --> DB
    R --> REP
    External -. implemented later .-> App
```

## Running locally

```bash
# Start Postgres/PostGIS + API (see docker-compose.yml)
docker compose up --build

# Or against a local database:
pip install .
export DATABASE_URL=postgresql+asyncpg://civix:civix@localhost:5432/civix
alembic upgrade head
uvicorn app.api.main:app --reload
```
