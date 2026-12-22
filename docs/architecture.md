# Civix AI: architecture

This page describes the backend on `integration/trust-stack` once this round's pull
requests (trip alerts, Expo push, flood risk, text matcher) are merged. Diagrams are
Mermaid; GitHub draws them. Older, longer notes are in
[civix-system-architecture.md](civix-system-architecture.md),
[routing-architecture.md](routing-architecture.md) and
[civix-road-evidence.md](civix-road-evidence.md).

## 1. System

One FastAPI application serves the citizen app, the municipal command centre and the
public pages. A Celery worker runs the background jobs. PostgreSQL with PostGIS holds
everything durable; Redis holds what must be shared between processes but may be lost
(open trips, rate-limit counters, the live alert channel). Photos go straight from the
phone to object storage (MinIO or S3) through signed links; the API never handles the
bytes. Models are files outside git, loaded by path or by name.

```mermaid
flowchart LR
  subgraph Clients
    M[Citizen app<br/>Expo / React Native]
    W[Web: command centre<br/>and public map]
  end
  subgraph Server
    API[FastAPI app<br/>app/api]
    WK[Celery worker + beat<br/>photo AI, rain ingest,<br/>alerts, live trip checks]
  end
  PG[(PostgreSQL + PostGIS<br/>reports, incidents, roads,<br/>evidence, alerts, audit)]
  RD[(Redis<br/>open trips, rate limits,<br/>alert channel)]
  S3[(Object storage<br/>MinIO / S3<br/>photos)]
  EXPO[Expo push service]
  OM[Open-Meteo<br/>rain]
  FILES[[Files outside git:<br/>OSM extract, ONNX detector,<br/>risk table, sentence model]]

  M -- HTTPS JSON, SSE --> API
  W -- HTTPS JSON, SSE --> API
  M -- signed PUT --> S3
  API <--> PG
  API <--> RD
  WK <--> PG
  WK <--> RD
  WK -- read photos --> S3
  WK -- push --> EXPO
  WK -- poll --> OM
  FILES -. loaded at start .-> API
  FILES -. loaded at start .-> WK
```

| Part | Where | What it does |
| --- | --- | --- |
| Sign-in | `app/api/routes/official_auth.py`, `app/security` | One login for citizens and staff; bearer tokens; roles decide permissions. Sign-in attempts are counted in Redis and fail closed if Redis is down. |
| Reports | `app/api/routes/core_observations.py`, `app/services/report_pipeline.py` | A citizen's report (GPS, category, description, photos) becomes an observation, is linked to a road, and is matched to an open incident or starts one. |
| Road evidence | `app/roadevidence` | Turns official closures, citizen reports, photo results and the risk table into a verdict per road stretch. |
| Routing | `app/routing` | A* over the imported OpenStreetMap network, with time-aware road conditions; live trips are re-checked when roads change. |
| Alerts | `app/alerts` | Saved areas, live trips and planned trips; alerts in English and Nepali; in-app, live stream, phone push; a CAP 1.2 feed of official alerts. |
| Photo AI | `app/photoai` | Runs an ONNX road-damage detector on report photos in the worker. |
| Open data | `app/api/routes/open311.py`, `/alerts/cap.xml` | Read-only Open311 GeoReport v2 and CAP 1.2. |

## 2. A report's life

```mermaid
stateDiagram-v2
  [*] --> Upload: phone asks for a signed upload<br/>(size and type bound into the link)
  Upload --> Checked: POST /media/uploads/{id}/complete<br/>(size, type, file signature)
  Checked --> Observation: POST /observations<br/>(GPS, category, text, photo ids)
  Observation --> RoadLink: nearest road stretch<br/>within the snap limit
  RoadLink --> Evidence: if it says something about the road<br/>(citizen report to road evidence)
  Observation --> Fusion: compare with open incidents nearby
  Fusion --> SameIncident: same problem<br/>(auto-merge, can be split)
  Fusion --> PossibleMatch: unsure:<br/>a person decides
  Fusion --> NewIncident
  SameIncident --> Incident
  NewIncident --> Incident
  PossibleMatch --> Incident: staff merge or keep separate
  state Incident {
    [*] --> UNVERIFIED
    UNVERIFIED --> VERIFIED: staff review
    VERIFIED --> ACKNOWLEDGED
    ACKNOWLEDGED --> ASSIGNED: responsible office<br/>(ward or municipality)
    ASSIGNED --> IN_PROGRESS
    IN_PROGRESS --> RESOLVED: needs an after-photo
    RESOLVED --> REOPENED: reporter says not fixed<br/>(within 7 days) or staff reopen
    REOPENED --> ASSIGNED
    UNVERIFIED --> DISMISSED
  }
  Incident --> [*]
```

Every status change goes through one state machine (`app/services/lifecycle.py`), which
refuses moves it doesn't list. Public visibility is a separate state
(`PublicVisibilityState`, see [civix-public-visibility.md](civix-public-visibility.md)):
the public API shows community-reported, AI-provisional, verified, alert and publicly
resolved incidents, never private or suppressed ones, and never who reported them.
The photo AI and the text matcher add signals; neither changes a status by itself.

## 3. Road-evidence fusion

Each road stretch gets one verdict from fixed rules (`app/roadevidence/rules.py`,
weights in `Params`, all uncalibrated first guesses).

```mermaid
flowchart TB
  OFF[Official closure or restriction<br/>road_updates] -->|decides alone| CL[CLOSED]
  CIT[Signed-in citizen reports<br/>blocked / difficult / passable] --> IND{2 or more<br/>independent people?}
  IND -- yes --> LB[score toward LIKELY_BLOCKED]
  IND -- no --> CAUT[score toward CAUTION only]
  PH[Photo AI result<br/>weight capped] --> CAUT
  RISK[Risk table: flood-prone relative<br/>percentile, confidence at most 0.65] --> SCALE{rain in the last<br/>3 h / 24 h?}
  RAIN[Rain grid<br/>Open-Meteo] --> SCALE
  SCALE -- scaled 0 to 1 --> CAUT
  SCALE -- no rain or feed down --> NONE[no effect]
  LB --> V{verdict}
  CAUT --> V
  PASS[Passable reports] -->|damp| V
  V --> S1[LIKELY_BLOCKED<br/>routing: 4x slower]
  V --> S2[CAUTION<br/>routing: 1.3x slower]
  V --> S3[OPEN / UNKNOWN]
```

Rules that matter most:

* Only an official closure removes a road from routing. Citizens, photos and the risk
  table can slow a road down, never close it.
* One person can't make a road "likely blocked": it needs at least two independent,
  signed-in reporters (different accounts, devices and addresses).
* A photo alone, or the risk table alone, never gets past CAUTION.
* The risk table only counts while it rains, scaled by a reporting-rate heuristic
  (reports rise past about 30 mm in 3 h or 50 mm in 24 h), and not at all when the
  rain feed is down.
* Evidence fades with time (half-lives in `Params`); every verdict lists its reasons.

Duplicate reports use a separate set of rules (`app/application/fusion.py`): category,
distance, time, road and photo or text similarity, each weighted; an auto-merge needs
the same category, closeness within a per-kind distance, and for point problems a
matching road or photo. The text matcher stays below the corroboration level, so text
never merges on its own.

## 4. Routing

```mermaid
flowchart LR
  OSM[OSM extract<br/>Kathmandu Valley] -->|scripts/build_kathmandu_routing_data.py| NET[(routing tables<br/>stretches, edges,<br/>access per vehicle)]
  NET -->|loaded once, reloaded on new import| G[RoadNetwork in memory]
  UPD[Official updates] --> COND
  EVD[Road-evidence verdicts] --> COND
  COND[RoadConditions:<br/>one answer per stretch,<br/>direction, time, vehicle] --> ASTAR
  G --> ASTAR[Time-aware A*<br/>FASTEST or SAFEST]
  REQ[POST /routes/plan<br/>origin, destination,<br/>vehicle, depart_at] --> ASTAR
  ASTAR --> ROUTE[route, explanation,<br/>or NO_SAFE_ROUTE with retry_after]
  ROUTE --> LIVE[Live trip in Redis]
  COND -. road changed .-> CHECK[re-check open trips]
  CHECK --> LIVE
  LIVE -->|SSE /routes/id/events| APP[app]
```

* Sources have a fixed priority: official (100) over verified report (50) over citizen
  report (20) over AI model (10); only the highest active one counts.
* A* asks for each stretch's condition at the time the traveller would reach it, so a
  closure starting in two hours doesn't affect a ten-minute trip.
* Speeds are estimates by road class, capped by OSM `maxspeed`; they are not measured
  Kathmandu traffic.

## 5. Alerts

```mermaid
sequenceDiagram
  participant B as Celery beat (every 30 s)
  participant J as Alert job (app/alerts/engine.py)
  participant DB as PostgreSQL
  participant R as Router (planned trips)
  participant X as Redis channel
  participant P as Push (Expo, off by default)
  participant A as App

  B->>J: scan_alerts
  J->>DB: road changes since the cursor<br/>(verdicts changed to LIKELY_BLOCKED or CLOSED,<br/>official closures that took effect)
  J->>DB: subscriptions covering those roads<br/>(saved areas, live trips)
  J->>DB: planned trips in their window now:<br/>blocked stretches on the route
  J->>R: re-plan around today's problems
  R-->>J: extra minutes, or no route
  J->>DB: rain over each subscription vs. thresholds
  J->>DB: store alerts (quiet period 2 h,<br/>6 an hour delivered, rest listed)
  J->>P: each delivered alert, in the phone's language
  P-->>J: SENT / NO_DEVICE / FAILED<br/>(unregistered phones removed)
  J->>X: publish
  X-->>A: SSE /alerts/events and /routes/id/events
  A->>DB: GET /alerts (in-app list, read marks)
```

* A reported verdict is worded as citizen reports, never as a closure; only officials
  "close" a road. Rain alerts say they are a reporting-rate heuristic, not a forecast.
* Text comes from fixed English and Nepali templates; nothing is machine-translated.
* The public CAP 1.2 feed (`/alerts/cap.xml`) carries official alerts only.

## 6. Where data lives, and what never goes in git

| Data | Where |
| --- | --- |
| Reports, incidents, alerts, audit log | PostgreSQL (with PostGIS for geometry) |
| Photos | Object storage; the database keeps keys and checks |
| Open trips, rate limits, live alerts | Redis (may be lost; trips expire) |
| OSM extract, ONNX detector, risk table, sentence model | Files outside git, named by path or model name |
| Private flood records | The private repository only |

No model weights, datasets, images or private records are committed; `.gitignore`
refuses the usual model and data file types.
