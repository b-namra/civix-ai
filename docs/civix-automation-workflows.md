# Automation workflows

HTTP transactions write the domain record and a `domain_events` outbox row.
Celery workers consume event IDs through Redis with late acknowledgement,
bounded retries, and idempotent event claiming. Failure remains visible in the
outbox; current state is never silently assumed.

```mermaid
sequenceDiagram
  participant API
  participant DB as PostGIS + outbox
  participant Worker
  participant Review
  API->>DB: observation + observation.received (one transaction)
  Worker->>DB: claim event
  Worker->>Worker: media/privacy/AI/fusion/GIS/environment/scoring
  Worker->>DB: incident + evidence links + versioned results
  Worker->>Review: task when policy requires
  Review->>DB: review + event + audit
  Worker->>DB: urban snapshot / heatmap / alert draft
```

Defined plans cover observation ingestion, critical candidates, verified
incidents, road disruption, resolution verification, staleness, and provider
refresh. Authoritative publication remains a separate command after required
verification and approval. Resolution may request citizen corroboration and
reopen on contradictory evidence. Staleness uses a versioned half-life policy,
requests re-verification, and reduces prominence without silently deleting the
incident.

Provider refresh persists normalized observations, upstream source,
observed/generated/fetched timestamps, units, quality/freshness, raw payload
where useful, and provider health. A failure can serve explicitly stale cached
data, never falsely fresh data.

