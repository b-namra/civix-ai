# Trust backend: one login, road evidence, risk table, replay, open trips

Backend only. No frontend file changed.

## 1. One login

Officials, citizens and the mobile app use the same login.

| Route | What it does |
| --- | --- |
| `POST /api/v1/auth/register` | A citizen account (`username`, `password`, `display_name`, `client` `WEB`/`MOBILE`). There is no role field; it is always `CITIZEN`. Off when `ALLOW_CITIZEN_SIGNUP=false`. |
| `POST /api/v1/auth/login` | Any account. Returns a bearer token. `client` says whether it is the web app or the phone. |
| `POST /api/v1/auth/logout`, `GET /api/v1/auth/me` | End the session; show who is signed in. |
| `/api/v1/auth/official/*` | The same login, limited to official roles (kept for the official screens). |

Every route reads `Authorization: Bearer <token>`. `get_principal` and
`require_permission` keep their names, so the incident, observation,
operations and report-pipeline routes didn't change. The identity-proxy
headers and `IDENTITY_PROXY_SHARED_SECRET` are gone; a forged header gets 401.

Officials' sessions last `OFFICIAL_SESSION_HOURS` (8), citizens'
`CITIZEN_SESSION_DAYS` (30). Wrong passwords lock an account for
`LOGIN_LOCKOUT_MINUTES` after `LOGIN_MAX_FAILURES`.

Migration `0008_trust_backend` renames `official_credentials` /
`official_sessions` to `account_credentials` / `account_sessions` (no data is
lost) and adds `client` to sessions.

## 2. Road evidence and the trust rules

Inputs, all judged on the server by `app/evidence/trust.py`:

* **Official closures** from road updates (full closures, both directions).
* **Citizen reports**: `POST /api/v1/road-evidence/reports` (and the older
  `POST /api/v1/routing/evidence`). Signing in is optional. The trust level
  comes from the login (`SIGNED_IN`, or `ANONYMOUS` without one); the body has
  no field for source, trust or confidence.
* **Photo-model results** (contract `1.0.0` from `ml/photo/contract.json`).
  No public endpoint: the report pipeline calls
  `RoadEvidenceService.submit_photo_result(...)`. The photo counts as its
  uploader, so a person's photo and their own report are one source.
* **The passability risk table** (section 3).

Rules:

1. An active official closure always wins: `CLOSED`, confidence 1.
2. Each independent source gets one vote (its newest word). All anonymous
   reports together are one source. Signed-in 1.0, anonymous 0.4,
   photo 0.6 × its confidence, risk table 0.5 × its confidence.
3. `IMPASSABLE` needs at least 2 independent sources saying blocked, at least
   one of them signed in, more blocked weight than clear weight, and blocked
   weight ≥ 1.5. So one photo, one person, or any number of anonymous reports
   never close a road.
4. Evidence fades: half-life 45 min for reports and 60 min for photos, gone
   after 4 h; risk rows fade over 24 h and are gone after 72 h.
5. Output: status (`CLOSED`, `IMPASSABLE`, `CAUTION`, `OPEN`, `UNKNOWN`), a
   confidence, and the reasons. Every change of verdict is stored in
   `road_assessments` with its reasons and evidence IDs.
6. Anonymous requests can never create official-level evidence. The database
   enforces it too: `OFFICIAL` trust only with kind `OFFICIAL_CLOSURE` and a
   named user.

What routing does with a verdict: `IMPASSABLE` blocks the stretch, `CAUTION`
slows it in proportion to the confidence. A `CAUTION` backed only by anonymous
reports is shown (`MAP_ONLY` reason) but doesn't change routes. Official
updates always take priority.

Reading the verdicts:

* `GET /api/v1/road-evidence/status` and `/status/{stretch_id}`: public; status,
  confidence and plain reasons, no evidence IDs or who sent what.
* `GET /api/v1/official/road-evidence/{stretch_id}/history`: officials with
  `view_internal_observations`; every stored verdict with reasons and evidence.

## 3. Risk table (`road_stretch_risk`)

Columns: `road_stretch_id`, `risk` (0–1), `confidence` (0–1), `assessed`
(with a time zone). The app contains no model code; it only reads the numbers.

* From the database table (default). Load it with
  `uv run python scripts/load_stretch_risk.py --file risk.csv [--dry-run] [--check-network]`.
  It replaces the whole table in one transaction and lists every problem in
  the file before loading anything.
* Or straight from a file: `STRETCH_RISK_FILE=/path/risk.csv` (CSV or JSON,
  re-read when the file changes).

The `RiskTable` protocol (`app/evidence/risk_table.py`) has file, table,
static and empty versions.

## 4. Replay

`POST /api/v1/replay` plays a list of timed events through the same rules,
in memory only, and returns frames of what changed. Nothing is stored, no
route changes, and every response says `"mode": "REPLAY"` with a notice.

Events: `CLOSURE` (with optional `until`), `CLOSURE_END`, `REPORT`
(`reporter` `SIGNED_IN`/`ANONYMOUS`, `source` to say which reports came from
the same person), `PHOTO` (`condition` and `confidence`), `RAINFALL`
(`mm_per_hour`, for listed stretches or the whole valley).

Rain never changes a status by itself. While it rains ≥ 2 mm/h, each risk row
counts as fresh evidence, scaled by `mm_per_hour / 20` (capped at 1); when the
rain stops, it fades like other evidence. Send `risk_rows` to use your own
rows, `step_minutes` for in-between frames, and `include_geometry` for each
changed stretch's line and road name. At most 2,000 frames.

## 5. Open trips in Redis

Planned routes and open trips are JSON values in Redis (`REDIS_URL`) instead
of one process's memory, so every API worker sees the same trips and a
restart doesn't lose them:

* `civix:route:{id}` (kept `STORED_ROUTE_HOURS`, 12) and `civix:trip:{id}`
  (kept `LIVE_TRIP_IDLE_MINUTES` after last seen; an open event stream keeps
  it alive), plus the set `civix:trips` for the background checker.
* `civix:trip:{id}:lock`: a short lock so two workers never change one trip at
  once. The background checker skips a trip another worker is changing.
* `civix:trip:{id}:events`: pub/sub; any worker's change wakes every worker's
  event stream for that trip.

If Redis is down, trip routes answer 503 `TRIP_STORE_UNAVAILABLE`. The demo
map and unit tests use an in-memory store with the same behaviour.
