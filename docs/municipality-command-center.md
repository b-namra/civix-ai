# Municipality Command Centre

## Information architecture

The municipality experience is a map-first operational workspace. The product header provides stable navigation, while the status bar answers city-level questions about condition, freshness, critical incidents, pending verification, road disruption and SLA pressure. A compact tool rail opens contextual functions without permanently reducing map width.

Incident queues are temporary drawers. Incident and heatmap inspectors appear only after a geographic selection. On tablets they overlay the map and remain dismissible.

## Map design

The command centre uses MapLibre with the OpenFreeMap Liberty basemap. Incident GeoJSON uses clustering. Marker colour represents severity, the centre symbol represents category, and outline treatment communicates verification. These channels are repeated in labels and do not depend on colour alone.

The deliberate layer drawer groups civic, environment, infrastructure and operational layers. A layer is disabled with a reason when its data source is unavailable. The client does not fabricate unavailable ward or hazard geometry.

Overall civic pressure is the default heatmap. Priority, observed rainfall and water-related modes reuse the canonical heat-cell contract. Selecting a cell shows its score components, explanations, contributing incidents, observation counts, verification, environmental context, sources and freshness.

## Human-in-the-loop workflows

The incident inspector preserves the original AI output and exposes classification, confidence, uncertainty and model version separately from human review. Authorized reviewers can confirm, correct, reject or request evidence. Material corrections require an evidence note. Server-side RBAC and municipality scope remain authoritative.

The AI review queue is ordered into critical, high and standard work, shows SLA age, and supports operational filtering without becoming a workforce-management system.

## Public visibility

Public visibility is independent of verification and operational state. The inspector displays the current public state and a plain-language citizen preview. Suppression requires a reason and explanation and is recorded as an audit event. Private and suppressed incidents are never silently deleted.

Public View changes the map to the same visibility allowlist used by the citizen API. It lets operators inspect the consequence of publication or suppression before acting.

## Alerting

An eligible incident can produce a geographically targeted alert draft with its evidence count, severity and expiry context. Approval and publication are separate server-side transitions. Critical alerts cannot be published unless the incident is human verified and the alert has already been approved.

## Rerouting and road restrictions

Road impact is displayed as a proposal with affected segments, confidence and alternative-route cost. A proposal is visually distinguished from an authoritative restriction. Only an authorized, human-approved and published routing action becomes an official closure.

## Assignment and resolution

Focused assignment stores a team, due time, priority and notes as an auditable incident event. Resolution requires a controlled resolution type and notes. A resolved incident enters `RESOLUTION_PENDING` public verification so Civix can request limited community confirmation. Contradicting evidence can trigger an explicit reopen action; history is retained.

## Realtime and failure behavior

React Query refreshes municipal data without a page reload. A production deployment can invalidate the same query keys from SSE or a websocket consumer. Map and provider freshness remain visible. If basemap connectivity fails, the UI reports that limitation without presenting an empty canvas as a functioning map.
