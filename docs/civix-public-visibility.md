# Public visibility

Operational truth and public presentation are separate. Current public state
is projected on the incident; every change is retained in
`public_visibility_decisions` and `incident_events`.

```mermaid
stateDiagram-v2
  [*] --> PRIVATE_REVIEW
  PRIVATE_REVIEW --> COMMUNITY_REPORTED
  PRIVATE_REVIEW --> AI_PROVISIONAL
  COMMUNITY_REPORTED --> VERIFIED_PUBLIC
  AI_PROVISIONAL --> VERIFIED_PUBLIC
  VERIFIED_PUBLIC --> PUBLIC_ALERT
  VERIFIED_PUBLIC --> RESOLVED_PUBLIC
  PUBLIC_ALERT --> RESOLVED_PUBLIC
  PRIVATE_REVIEW --> SUPPRESSED
  COMMUNITY_REPORTED --> SUPPRESSED
  AI_PROVISIONAL --> SUPPRESSED
```

The public API returns only community-reported, AI-provisional, verified,
alert, or publicly resolved incidents. Private and suppressed incidents return
the same 404 response as missing records. Public responses omit submitter
identity, raw payloads, actors, internal review notes, audit history, and
original media. Only privacy-processing state `COMPLETE` and a distinct public
object key can surface.

Suppression never deletes evidence and must include a reviewer, reason code,
timestamp, and explanation. Verified/public-alert states require completed
human verification.

