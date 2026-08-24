# Civix data model

```mermaid
erDiagram
  MUNICIPALITY ||--o{ WARD : contains
  MUNICIPALITY ||--o{ USER : scopes
  MUNICIPALITY ||--o{ OBSERVATION : receives
  MUNICIPALITY ||--o{ INCIDENT : owns
  OBSERVATION ||--o{ OBSERVATION_MEDIA : has
  MEDIA_ASSET ||--o{ OBSERVATION_MEDIA : supplies
  INCIDENT ||--o{ INCIDENT_OBSERVATION : fuses
  OBSERVATION ||--o{ INCIDENT_OBSERVATION : evidences
  INCIDENT ||--o{ INCIDENT_EVENT : records
  INCIDENT ||--o{ INCIDENT_REVIEW : reviewed_by
  INCIDENT ||--o{ PUBLIC_VISIBILITY_DECISION : publishes
  INCIDENT ||--o{ ALERT : creates
  INCIDENT ||--o{ ROAD_STATE : causes
  MUNICIPALITY ||--o{ URBAN_STATE_SNAPSHOT : snapshots
  MUNICIPALITY ||--o{ HEATMAP_CELL : derives
```

## Canonical records

`observations` stores source provenance, submitter/AI categories, geometry,
confidence/quality, timestamps, verification state, and raw metadata. Media
bytes are never stored in PostgreSQL. `media_assets` stores object keys,
integrity, processing state, and distinct original/public/thumbnail variants.

`incidents` holds current operational projections for a durable real-world
event. `incident_observations` is the canonical many-to-many, reversible link
and stores the fusion decision, score version, and explanation. The legacy
direct `observations.incident_id` is retained temporarily for compatibility and
backfilled into this link table by migration 0004.

`incident_events` and `public_visibility_decisions` are append-only histories.
Mutable incident columns are projections, not the only record of a decision.
Suppression requires an actor, reason code, and explanation.

## Reproducibility

AI analyses retain model version, media hash, inference time, uncertainty, and
only outputs actually produced. Fusion/scoring links retain rule versions and
components. GIS/environment snapshot timestamps and `urban_state_snapshots`
allow later reconstruction of what was known at decision time.

