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


## What runs today for `observation.received`

Only fusion, road snapping, scoring-input assessment and review policy are
implemented. Media validation, privacy processing, AI inference, environmental
enrichment and urban-state updates are still planned.

- Celery beat polls the outbox every 5 seconds (`app/worker.py`). One row is
  claimed with `FOR UPDATE SKIP LOCKED` (`app/services/outbox.py`).
- A failed event records `attempts` and `last_error` and backs off; after 8
  attempts it stays unprocessed for a person to inspect.
- `app/services/report_pipeline.py` compares the report with open incidents
  within 250 m and 48 h. It merges only on a score of at least 0.78, the same
  known category, and within that category's merge distance (unless image
  similarity corroborates). Point problems also need a matching road or image.
  The distances are uncalibrated defaults in `MERGE_RULES`
  (`app/application/fusion.py`). Anything uncertain becomes a separate incident
  marked `MERGE_REVIEW`.
- Officials with verify permission review those under `/api/v1/duplicates`:
  list, `{id}/merge`, `{id}/keep-separate` and `merges/{merge_id}/undo`. Each
  call is written to `audit_log`; a merge dismisses the source, never deletes it.
- Severity, confidence and priority stay null until real inputs exist.
  Incidents stay `PRIVATE_REVIEW`.
- Photo AI implements `PhotoAnalyser` (`app/application/photo_analysis.py`).
