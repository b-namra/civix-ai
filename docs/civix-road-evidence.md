# Road evidence, replay, trips and sign-in (backend)

## One login
`POST /api/v1/auth/login` (and `/auth/register` for citizens, `/auth/logout`, `/auth/me`) is the only sign-in. Officials, citizens and the mobile app all send `Authorization: Bearer <token>`. Role and municipality come from the `users` row. Sign-up can only create a CITIZEN. Official accounts come only from the admin command `python -m app.security.admin` (run on the server with its database credentials), or `scripts/create_dev_official.py` on a laptop. No HTTP route creates one; a test reads every route to check. The old `/auth/official/*` paths are the same handlers. The identity-proxy secret and the `X-Civix-*` headers are gone.

## Road evidence service (`app/roadevidence/`)
Inputs for one road stretch: official closures (`road_updates`), signed-in citizen reports, photo-model results, and the passability risk table. Output: a status (`CLOSED`, `LIKELY_BLOCKED`, `CAUTION`, `OPEN`, `UNKNOWN`), a confidence, and the reasons, stored in `road_assessments`.

| Rule | Where it is enforced |
| --- | --- |
| An official closure always wins; reports cannot reopen it | `rules.assess`, step 1 |
| Several independent citizens beat one (needs 2 different signed-in users) | `min_independent_blockers` |
| One photo alone never closes a road (photo weight is capped; needs 2 citizens too) | `photo_cap` |
| Evidence decays (half-life 90 min, ignored after 6 h) | `decay`, `max_age` |
| Anonymous requests are stored but never counted, so they can never create official-level evidence | `Source.ANONYMOUS`; only `/official/road-updates` (an authenticated official) makes official evidence |
| The risk table only raises suspicion, and only while it rains (see below) | `risk_cap`, `risk_confidence_cap`, `rain_scale` |
| One account counts once; accounts younger than 3 days count 0.15 of a normal one | `new_account_age`, `new_account_factor` |
| At most one report counts per network address, and per device, per stretch in 6 h | `source_window`; addresses and device ids are stored only as keyed hashes |
| A citizen verdict never removes a road from the routing graph | `store.effect_for`, `max_reported_time_factor` |

All weights are in `rules.Params` and are **uncalibrated first guesses**. `GET /api/v1/routing/stretches/{id}/assessment?history=N` shows the current verdict and past ones with their reasons. Routing receives `LIKELY_BLOCKED` as a 4x slowdown and `CAUTION` as a 1.3x slowdown, capped at 4x, at citizen priority. Neither blocks any vehicle: only an official closure removes a stretch. Any official update on the same stretch overrides them.

## Abuse limits on reports
`POST /routing/evidence` is limited per signed-in account (`REPORTS_PER_ACCOUNT`, default 20) and per network address (`REPORTS_PER_ADDRESS`, default 40) per `REPORT_RATE_WINDOW_SECONDS` (default 3600), counted in Redis so every API process shares them. Over the limit: `429 RATE_LIMITED` with `Retry-After`. If Redis is down: `503 REPORTS_UNAVAILABLE` (it never waves reports through). The address is the socket address unless `TRUSTED_PROXY_HOPS` says how many proxies may set `X-Forwarded-For`. The app may send a stable install id as `X-Device-Id`. Set `REPORT_HASH_SECRET` in production.

## Risk table
`road_stretch_risk(road_stretch_id, risk, confidence, assessed, assessed_at)` is read from the table, or from a CSV/JSON file set in `ROAD_RISK_TABLE_FILE`. Load a file into the table with `python -m app.roadevidence.risk_table file.csv`. Files may be gzipped (`.csv.gz`). The passability model's table (`scripts/fetch_risk_table.py` fetches it from `ml/passability-public`) is keyed by OSM way parts; each routing stretch then takes the highest-risk assessed part of its OSM ways. A file without `assessed_at` is a static ranking and does not fade with time. The app shows the table as "flood-prone (relative)" (`app/roadevidence/flood_prone.py`). Bad rows are all reported, none are silently skipped. The app contains no model code; a test checks that.

What the numbers mean: `risk` is a relative percentile index (how a stretch ranks against the others), not a probability, and the model behind it ignores rain. So:
* its confidence is capped at 0.65, whatever the row says;
* a row with `assessed=false` carries no signal;
* its weight is multiplied by `scale = min(1, max(rain_3h / 30 mm, rain_24h / 50 mm))`, so with no rain it has no effect. This scale is a **reporting-rate heuristic, not a flood probability**: citizens' flood reports rise past about 30 mm in 3 h or 50 mm in 24 h (`rain_report_rate_short_mm`, `rain_report_rate_long_mm` in `rules.Params`).

Live rain: the Celery job `civix.ingest_rain` (`app/rain/`, every 15 min) asks Open-Meteo, in one keyless request, for the last 24 hours of hourly precipitation at the centre of each 0.025-degree cell over the valley, and stores the 3 h and 24 h totals in `rain_cell_totals`. Open-Meteo is free for non-commercial use (under 10,000 calls a day) and its data is CC BY 4.0, so the attribution is shown by `GET /routing/rain`. Live routing reads the totals for the cell under each stretch (`SqlRainSource`). If the last fetch failed, or the last good one is over 90 minutes old, `rain_feed_status.ok` is false and the risk table has no effect (reason `RAIN_FEED_DOWN`). Stretches whose risk row could reach the caution line alone are re-assessed while it rains, even with no reports.

## Reports linked to roads
A citizen's GPS report (`POST /observations`, or `POST /routing/evidence` with `latitude` and `longitude`) is linked to the nearest stretch within `Params.report_snap_max_m` (40 m). Civic reports with no road in range are kept unlinked and say so. When the report's `road_condition`, or its category, says something about the road, it becomes that citizen's road report, with the same independence checks and limits. `GET /observations/mine` shows each report's road and its status now.

## Replay
`POST /api/v1/replay` takes timed events (`CLOSURE`, `REPORT`, `PHOTO`, `RAINFALL`), optional `sample_minutes` and an optional `trip`. It runs the same rules on a private in-memory board and stores nothing. At most 500 events, 200 frames, 7 days. A `RAINFALL` event's `mm_per_hour` holds until its `until` or the next `RAINFALL` for that stretch; rain is summed over the 3 h and 24 h windows and only scales the risk table (from `risk_rows` in the request, or the server's table). Each frame shows the rain totals per stretch, and the response's `rain_model` block explains the rules.

## Open trips
Open trips are JSON in Redis (`civix:trip:<id>`), expiring after `LIVE_TRIP_IDLE_MINUTES`; the API process keeps no trip registry. Changes are published on a Redis channel so event streams on other processes wake up. If Redis is down the API answers `503 TRIP_STORE_UNAVAILABLE`; it never falls back to memory. `TRIP_STORE=memory` exists for tests only.
