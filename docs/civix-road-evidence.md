# Road evidence, replay, trips and sign-in (backend)

## One login
`POST /api/v1/auth/login` (and `/auth/register` for citizens, `/auth/logout`, `/auth/me`) is the only sign-in. Officials, citizens and the mobile app all send `Authorization: Bearer <token>`. Role and municipality come from the `users` row. Sign-up can only create a CITIZEN; official accounts come from `scripts/create_dev_official.py` or an administrator. The old `/auth/official/*` paths are the same handlers. The identity-proxy secret and the `X-Civix-*` headers are gone.

## Road evidence service (`app/roadevidence/`)
Inputs for one road stretch: official closures (`road_updates`), signed-in citizen reports, photo-model results, and the passability risk table. Output: a status (`CLOSED`, `LIKELY_BLOCKED`, `CAUTION`, `OPEN`, `UNKNOWN`), a confidence, and the reasons, stored in `road_assessments`.

| Rule | Where it is enforced |
| --- | --- |
| An official closure always wins; reports cannot reopen it | `rules.assess`, step 1 |
| Several independent citizens beat one (needs 2 different signed-in users) | `min_independent_blockers` |
| One photo alone never closes a road (photo weight is capped; needs 2 citizens too) | `photo_cap` |
| Evidence decays (half-life 90 min, ignored after 6 h) | `decay`, `max_age` |
| Anonymous requests are stored but never counted, so they can never create official-level evidence | `Source.ANONYMOUS`; only `/official/road-updates` (an authenticated official) makes official evidence |
| The risk table only raises suspicion; it cannot block a road | `risk_cap` |

All weights are in `rules.Params` and are **uncalibrated first guesses**. `GET /api/v1/routing/stretches/{id}/assessment?history=N` shows the current verdict and past ones with their reasons. Routing receives `LIKELY_BLOCKED` as a closure and `CAUTION` as a 1.3x slowdown, both at citizen priority, so any official update on the same stretch overrides them.

## Risk table
`road_stretch_risk(road_stretch_id, risk, confidence, assessed)` is read from the table, or from a CSV/JSON file set in `ROAD_RISK_TABLE_FILE`. Load a file into the table with `python -m app.roadevidence.risk_table file.csv`. Bad rows are all reported, none are silently skipped. The app contains no model code; a test checks that.

## Replay
`POST /api/v1/replay` takes timed events (`CLOSURE`, `REPORT`, `PHOTO`, `RAINFALL`), optional `sample_minutes` and an optional `trip`. It runs the same rules on a private in-memory board and stores nothing. At most 500 events, 200 frames, 7 days. Rainfall is read with a crude proxy (mm/h ÷ 60) and says so in the response.

## Open trips
Open trips are JSON in Redis (`civix:trip:<id>`), expiring after `LIVE_TRIP_IDLE_MINUTES`; the API process keeps no trip registry. Changes are published on a Redis channel so event streams on other processes wake up. If Redis is down the API answers `503 TRIP_STORE_UNAVAILABLE`; it never falls back to memory. `TRIP_STORE=memory` exists for tests only.
