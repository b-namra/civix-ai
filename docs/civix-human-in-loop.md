# Human-in-the-loop policy

The centralized `ConsequenceAwareReviewPolicy` evaluates category, confidence,
severity, road class, exposure, nearby critical infrastructure, observation
count, source trust, and proposed public consequence.

```mermaid
flowchart TD
  Candidate[Incident candidate] --> Policy[Evaluate versioned policy]
  Policy -->|NONE| Provisional[Policy-allowed provisional state]
  Policy -->|VISIBILITY_REVIEW| Queue[Reviewer queue]
  Policy -->|HUMAN_VERIFICATION| Verify[Evidence verification]
  Policy -->|SUPERVISOR_APPROVAL| Supervisor[Supervisor approval]
  Verify --> Decision{Confirm / correct / reject / more evidence}
  Supervisor --> Publish{Approve publication?}
  Decision --> Events[Append incident review + event + audit]
  Publish --> Events
```

High-severity flood, landslide, sinkhole, primary-road disruption, or critical
facility exposure requires verification. Any authoritative alert, closure, or
reroute requires supervisor approval. High-severity single-observation cases
are escalated for corroboration. AI-only evidence never issues an authoritative
emergency warning.

Policy records are municipality-scoped and versioned. The built-in rule set is
the safe default; stored policies can be introduced through a validated admin
service without adding endpoint-specific `if critical` branches.

