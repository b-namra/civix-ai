# Civix system architecture

## Scope

Civix maintains an evidence-backed representation of civic conditions. An
`Observation` is a source fact; an `Incident` is a persistent, fused real-world
event. They are never interchangeable. The existing FastAPI, async SQLAlchemy,
PostGIS, OSM context, environmental snapshots, routing engine, and Next.js
municipal client remain in place. This phase adds the canonical backend core.

```mermaid
flowchart LR
  Citizen[Citizen clients] --> PublicAPI[Public API]
  Municipal[Municipal client] --> Proxy[OIDC identity proxy]
  Proxy --> MunicipalAPI[Municipal API + RBAC]
  PublicAPI --> Core[FastAPI application]
  MunicipalAPI --> Core
  Core --> PG[(PostgreSQL + PostGIS)]
  Core --> S3[(Private/Public S3 buckets)]
  Core --> Outbox[(Domain-event outbox)]
  Outbox --> Worker[Celery workers]
  Worker --> Redis[(Redis)]
  Worker --> Providers[Open-Meteo / BIPAD / local OSM]
  Worker --> PG
```

## Boundaries

- API routes orchestrate only; domain/application services own decisions.
- The identity provider authenticates; Civix enforces permissions and tenant
  boundaries server-side. Direct role headers without the proxy secret fail.
- Original media stays private. Only a separate privacy-processed object key is
  eligible for a public response.
- The transactional `domain_events` outbox is the reliability boundary between
  HTTP writes and background work. Consumers must claim events idempotently.
- PostGIS performs runtime spatial queries against imported local GIS. Public
  geocoders are not a runtime dependency.
- The Next.js design is intentionally unchanged in this backend phase.

## Deployment

Local Compose provides PostGIS, Redis, MinIO, the API, and a Celery worker.
Production should pin container digests, terminate TLS at the identity proxy,
use managed secrets, create private/public buckets with separate policies, and
run migrations as a release step rather than in every application replica.

