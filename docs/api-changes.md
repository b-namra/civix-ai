# API changes for the web and mobile apps

This lists every change to sign-in, headers, endpoints and request bodies between
`main` and `integration/trust-stack` (PR #1, #2, #3, the report pipeline and
`feat/road-evidence`, merged in that order). The full machine-readable contract
is [`docs/openapi.json`](openapi.json), exported from the merged app.

All paths start with `/api/v1`. Times are ISO-8601 with a time zone.

## 1. Sign-in: one login, one header

**Before.** Staff routes trusted four headers set by an identity proxy:
`X-Civix-User-Id`, `X-Civix-Role`, `X-Civix-Municipality-Id` and
`X-Civix-Identity-Secret` (checked against `IDENTITY_PROXY_SHARED_SECRET`).

**After.** Those headers and the secret are gone; sending them does nothing
(a staff route answers 401). Officials, citizens and the mobile app all sign in
the same way and send one header:

```
Authorization: Bearer <token>
```

The role and municipality come from the database, never from the request.

| Endpoint | Body | Answer |
| --- | --- | --- |
| `POST /auth/login` | `{"username", "password"}` | `200 LoginResponse` |
| `POST /auth/register` | `{"username", "password", "municipality_code"?, "display_name"?}` | `201 LoginResponse`, always a CITIZEN |
| `GET /auth/me` | header only | `200 OfficialResponse` |
| `POST /auth/logout` | header only | `204` |
| `/auth/official/login`, `/me`, `/logout` | same | old names for the same handlers; there is no `/auth/official/register` |

```http
POST /api/v1/auth/login
{"username": "asha_k", "password": "a long enough password"}

200
{
  "token": "Qy1n...43 characters...",
  "token_type": "bearer",
  "expires_at": "2026-12-19T13:00:00Z",
  "official": {
    "username": "asha_k", "display_name": null, "role": "CITIZEN",
    "municipality_id": "6f0c...", "municipality_name": "Kathmandu",
    "session_expires_at": "2026-12-19T13:00:00Z"
  }
}
```

* `register` refuses unknown fields with 422, so a `"role"` field is an error,
  not ignored. `municipality_code` may be left out when the server sets
  `DEFAULT_MUNICIPALITY_CODE` (as in the demo); without either it is a 422. Passwords need at least 10 characters. Usernames are 3 to 64 of
  `A-Z a-z 0-9 _ . -`, compared without case.
* Errors: `401 {"detail": {"code": "LOGIN_FAILED"}}` (the same message whether
  the user exists or not), `429 TOO_MANY_ATTEMPTS`, `409 USERNAME_TAKEN`,
  `422 INVALID_SIGNUP`.
* A token that is sent but expired or revoked gets `401` with
  `{"detail": {"code": "SESSION_EXPIRED"}}` and `WWW-Authenticate: Bearer`,
  even on routes where signing in is optional. Sign in again; don't retry
  anonymously.
* A citizen token on a staff route gets `403 {"detail": {"code": "FORBIDDEN"}}`
  (or `"Missing permission: ..."` on the older incident routes).
* Official accounts are made only by a server command
  (`python -m app.security.admin`); no HTTP route creates one.

Sign-in and sign-up allow `SIGNIN_ATTEMPTS_PER_ADDRESS` (20) attempts per network
address per `SIGNIN_WINDOW_SECONDS` (300), on top of the account lockout. The counter is
in Redis, shared by every API process: past the limit `429 TOO_MANY_ATTEMPTS` with
`Retry-After`; if Redis can't be reached, `503 SIGN_IN_UNAVAILABLE` (it never lets
everyone through), as report limits already do.

### Routes whose header changed (body unchanged)

These took the `X-Civix-*` headers and now take `Authorization: Bearer`:

`GET /incidents`, `GET /incidents/{id}`, `GET /incidents/{id}/actions`,
`POST /incidents/{id}/actions/alerts`, `/assignment`, `/reopen`, `/resolution`,
`/review`, `/visibility`, `POST /alerts/{id}/approval`, `GET /map/heatmaps`,
`GET /map/incidents`, `GET /map/roads`, `POST /media/uploads`,
`GET /observations`, `POST /observations`, `GET /observations/{id}`,
`POST /routes`, `POST /routes/{action_id}/approval`.

```http
Before:  GET /api/v1/incidents
         X-Civix-User-Id: 2b1e...   X-Civix-Role: MUNICIPAL_OPERATOR
         X-Civix-Municipality-Id: 6f0c...   X-Civix-Identity-Secret: ...
After:   GET /api/v1/incidents
         Authorization: Bearer Qy1n...
```

## 2. Road reports: `POST /routing/evidence`

**Before.** No sign-in. The body could carry `source_type` and `confidence`;
every report was stored as an anonymous, pending citizen report.

**After.**

* Body: `condition`, and either `road_segment_id` or `latitude` + `longitude`
  (GPS), plus `notes`? and `media_reference`?. With GPS the report is linked to
  the nearest road stretch within 40 m (`report_snap_max_m` in `rules.Params`);
  with no road that close it is refused with
  `422 {"detail": {"code": "NO_ROAD_WITHIN_RANGE", "message"}}`, because a road
  report needs a road (a civic report through `/observations` is kept unlinked
  instead). `source_type` and `confidence` are refused with 422: the server
  decides what a report is worth.
* Optional `Authorization: Bearer`. A signed-in citizen counts as one voice; an
  anonymous report is stored and never counted.
* New optional header `X-Device-Id`: a stable, random install id from the
  mobile app (up to 128 characters). It is stored only as a keyed hash and lets
  the server count one device once.
* Rate limits per account (default 20) and per network address (default 40) per
  hour: `429 {"detail": {"code": "RATE_LIMITED", "scope": "account" | "address"}}`
  with `Retry-After` in seconds. `503 REPORTS_UNAVAILABLE` if the limiter is down.
* `provenance` in the answer now says `"signed_in"` and `"counted"`.
* The answer also has `road_stretch_id`, `road_status` (`ok`, `caution`,
  `likely_blocked` or `closed`, the road's status right after this report) and,
  for a GPS report, `road_link` (`{"reason": "LINKED", "distance_m", "max_m"}`).

```http
Before:  POST /api/v1/routing/evidence
         {"road_segment_id": "osm:...", "condition": "IMPASSABLE",
          "source_type": "CITIZEN_REPORT", "confidence": 0.9}
After:   POST /api/v1/routing/evidence
         Authorization: Bearer Qy1n...        (optional)
         X-Device-Id: 7d3f0c1e-...            (optional, mobile)
         {"latitude": 27.7001, "longitude": 85.303, "condition": "IMPASSABLE", "notes": "knee-deep"}

201 {"id": "...", "source_type": "CITIZEN_REPORT", "road_segment_id": "st-c0e3...",
     "verification_status": "PENDING", "observed_at": "...", "expires_at": "...",
     "provenance": {"submitted_via": "Civix API", "verification_control": "server",
                    "signed_in": true, "counted": true},
     "road_stretch_id": "st-c0e3...", "road_status": "caution",
     "road_link": {"reason": "LINKED", "distance_m": 11.1, "max_m": 40.0}, ...}
```

What reports do to routing: several independent, settled citizen accounts make a
road `LIKELY_BLOCKED`, which slows it 4x on routes (never more). It never closes
the road. Only an official closure removes a road, and only then does a live
trip show `BLOCKED_AHEAD`. Accounts younger than 3 days count for little, and one
address or device counts once per stretch in 6 hours.

New: `GET /routing/stretches/{stretch_id}/assessment?history=N` returns
`{"road_stretch_id", "status", "confidence", "reasons": [{"code", "text",
"source", "weight", "ref", "age_minutes"}], "computed_at", "history"?}`.
Statuses: `CLOSED`, `LIKELY_BLOCKED`, `CAUTION`, `OPEN`, `UNKNOWN`. Reason codes
the app may want to show include `OFFICIAL_CLOSURE`, `INDEPENDENT_CITIZENS`,
`NEEDS_MORE_CITIZENS`, `ANONYMOUS_IGNORED`, `NEW_ACCOUNTS_DISCOUNTED`,
`SAME_SOURCE_IGNORED`, `RISK_TABLE`, `RISK_NO_RAIN`, `RISK_NOT_ASSESSED`.

`road_status` means: `closed` (an official closure), `likely_blocked` (several
independent citizens), `caution` (one citizen, photos, or the risk table in rain),
`ok` (nothing counted against the road).

### Civic reports: `POST /observations` (changed answer, new optional field)

The body is unchanged apart from one new optional field, `road_condition`
(`PASSABLE`, `SHALLOW`, `DIFFICULT`, `DANGEROUS`, `IMPASSABLE`). The report's GPS
is linked to the nearest road stretch within 40 m. When `road_condition`, or else
the category, says something about the road, the report also goes to the road
evidence service as this citizen's road report (fallen tree, obstruction and
landslide mean impassable; flood and sinkhole dangerous; waterlogging, road
damage, pothole and construction difficult; dumping, utilities and other say
nothing). It gets the same per-account and per-address limits as road reports,
but the civic report is always stored: only the road part is skipped. The
optional `X-Device-Id` header counts here too.

```json
Before: 202 {"observation_id": "...", "duplicate": false}
After:  202 {"observation_id": "...", "duplicate": false,
             "road_stretch_id": "st-c0e3...", "road_status": "caution",
             "road_link": {"reason": "LINKED", "distance_m": 11.1, "max_m": 40.0,
                           "message": "Linked to the road 11 m from the report."},
             "road_report": {"submitted": true, "condition": "IMPASSABLE", "reason": null}}
Far from a road: "road_stretch_id": null, "road_status": null,
             "road_link": {"reason": "NO_ROAD_WITHIN_RANGE", "distance_m": null, "max_m": 40.0,
                           "message": "No mapped road within 40 m, so the report is stored but not linked to a road."},
             "road_report": {"submitted": false, "condition": null, "reason": "NO_ROAD_WITHIN_RANGE"}
```

`road_report.reason` can also be `SAYS_NOTHING_ABOUT_THE_ROAD`, `NO_ROAD_MAP`,
`RATE_LIMITED` or `REPORTS_UNAVAILABLE`. A duplicate (same `source_id`) answers
with `road_stretch_id` and `road_status` too.

### My reports: `GET /observations/mine?limit=100` (new, signed in)

The one "my reports" endpoint (the citizen app's version). Newest first, the
caller's civic reports, each with its incident and its road:

```json
[
  {"observation_id": "...", "client_id": "phone-123", "category": "FALLEN_TREE",
   "description": null, "latitude": 27.7001, "longitude": 85.303,
   "observed_at": "...", "received_at": "...",
   "incident": {"id": "...", "status": "RESOLVED", "resolved_at": "...",
                "confirmed_by_reporter": false, "can_respond": true, "respond_until": "...",
                "resolution": {"resolution_type": "REPAIRED", "note": "...",
                               "after_photo_recorded": true,
                               "after_photo_url": "https://...signed, works for 5 minutes"}},
   "road_stretch_id": "st-c0e3...",
   "road_status": {"status": "LIKELY_BLOCKED", "label": "likely_blocked",
                   "confidence": 0.58, "reasons": ["CITIZEN_BLOCKED", "INDEPENDENT_CITIZENS"]},
   "road_condition": "IMPASSABLE"}
]
```

Each row also has `photo_ai`: `null` with no photos;
`{"status": "not_assessed", "reason": "CIVIX_DAMAGE_MODEL is not set", "photos": 1}`
when photo AI is off; `{"status": "pending", "photos": 1}` before the worker
has looked; and when it has (here a report with two photos):

```json
{"status": "assessed",
 "model_version": "general_v1_small+3f2a9c1e0b7d",
 "detections": [
   {"class": "pothole", "category": "road_damage", "confidence": 0.81,
    "box": [0.12, 0.40, 0.31, 0.58], "media_asset_id": "7b1e0c52-..."}
 ],
 "road_condition": "DIFFICULT",
 "photos": 2,
 "photos_assessed": 2,
 "per_photo": [
   {"media_asset_id": "7b1e0c52-...", "position": 0, "status": "assessed",
    "road_condition": "DIFFICULT",
    "detections": [
      {"class": "pothole", "category": "road_damage", "confidence": 0.81,
       "box": [0.12, 0.40, 0.31, 0.58], "media_asset_id": "7b1e0c52-..."}
    ]},
   {"media_asset_id": "c04d9a11-...", "position": 1, "status": "assessed",
    "road_condition": null, "detections": []}
 ]}
```

- `per_photo` (new): one entry per photo that has a result, in the report's photo
  order. `position` is the photo's place in the report (0 is the first photo sent);
  `media_asset_id` is the id from `POST /media/uploads`. Draw each entry's boxes on
  its own photo. A photo not looked at yet has no entry.
- `detections`: the report's strongest boxes across all its photos (at most 10), each
  now with `media_asset_id`, the photo it is on.
- Boxes are `[x1, y1, x2, y2]` as fractions of the photo's width and height, the
  photo turned upright as people see it (EXIF rotation applied).
- `status` per photo: `assessed`, or `failed` (never uploaded, or couldn't be read).
  `road_condition` is set only when that photo counted for the road the report is on.
- Results stored before this change read the same way: their boxes get
  `media_asset_id` from the photo they were stored for.

`POST /observations` answers with the same `photo_ai` field (never `assessed` yet).

`road_status` is the road's verdict now; `status` is the rules' word (`CLOSED`,
`LIKELY_BLOCKED`, `CAUTION`, `OPEN`, `UNKNOWN`) and `label` the four-word form
(`closed`, `likely_blocked`, `caution`, `ok`). It is `null` for a report not
linked to a road. `incident` is `null` until the report is processed.

## 3. Route planning

`POST /routes/plan` and `POST /routes/compare` take two new optional fields:

```json
Before: {"origin": {"lat": 27.70, "lon": 85.30}, "destination": {"lat": 27.69, "lon": 85.32},
         "mode": "FASTEST"}
After:  {"origin": {"lat": 27.70, "lon": 85.30}, "destination": {"lat": 27.69, "lon": 85.32},
         "mode": "FASTEST", "vehicle": "MOTORCYCLE", "depart_at": "2026-12-19T09:30:00+05:45"}
```

`vehicle` is `CAR` (default), `MOTORCYCLE` or `FOOT`. `depart_at` defaults to now.
The answer (`RouteResponse`, also from `GET /routes/{id}`) gains `vehicle`,
`depart_at`, `arrive_at` and `calculation_ms`; each road segment gains
`osm_way_ids`, `access` and `partial`. In live mode there is no demo data: with
no imported map the answer is an error, not a made-up route.

New: `GET /routing/network` (which map is in use: source, import version, size,
bounds).

New: `GET /routing/rain` (public): whether live rain is in use.
`{"source": "open-meteo", "attribution": "Weather data by Open-Meteo.com (CC BY 4.0)",
"risk_scale": "reporting-rate heuristic, not a flood probability: ...",
"available": true, "last_success_at": "...", "cells": 24, "wet_cells": 3}`. When
`available` is false (the last fetch failed or is over 90 minutes old) the risk
table has no effect on routes, and assessments show the reason
`RAIN_FEED_DOWN`. Show the attribution wherever rain-based risk is shown.

### Flood-prone roads (new, public)

The passability model's risk table (`road_stretch_risk.csv.gz` from the public branch
`ml/passability-public`, fetched with `scripts/fetch_risk_table.py`) is loaded at
startup from `ROAD_RISK_TABLE_FILE`. The app shows it as **"flood-prone
(relative)"**: a percentile ranking of how prone a road is to reported problems, not
a probability of flooding, scaled by live rain with the rules' reporting-rate
heuristic. Stretches the model did not assess show nothing.

* `GET /routing/stretches/{id}/assessment` adds `flood_prone`: `null`, or
  `{"label": "flood-prone (relative)", "percentile", "confidence" (at most 0.65),
  "rain_scale" (0 to 1), "rain_available", "active" (rain scale above 0),
  "weight_now" (what it adds to the caution score now), "note"}`.
* `GET /routing/flood-prone?bbox=west,south,east,north&min_percentile=80&limit=2000`:
  a GeoJSON `FeatureCollection` of LineStrings for the map, with the same properties
  plus `road_stretch_id` and `name`; `truncated` is true past `limit`. The box is at
  most 0.25 square degrees (`422` otherwise).
* `GET /routing/risk-table`: what is loaded (`file`, `rows`, `assessed_rows`,
  `id_scheme`, `static`, `loaded_at`), or `{"loaded": false}`.

The table's ids are OSM way parts (`<way id>-<k>`), so each map stretch takes the
highest-risk assessed part of the OSM ways it was built from (a way-level
approximation; the file has no geometry). On the full Kathmandu import this matches
78,343 of 93,382 stretches (84%).

## 4. Live trips (new)

Plan a route, then follow it with its `id` as the trip id:

| Endpoint | Body | Answer |
| --- | --- | --- |
| `GET /routes/{trip_id}/live` | | `TripStatus` |
| `GET /routes/{trip_id}/events` | | Server-Sent Events |
| `POST /routes/{trip_id}/position` | `{"lat", "lon"}` | `TripStatus` with `off_route_m` |
| `POST /routes/{trip_id}/accept` | `{"proposal_id"}` | `TripStatus` (switches route) |
| `POST /routes/{trip_id}/keep` | `{"proposal_id"}` | `TripStatus` (stays on route) |

`TripStatus`: `trip_id`, `route_id`, `state` (`OK`, `BLOCKED_AHEAD`, `NO_ROUTE`),
`blockage`, `proposal`, `eta`, `remaining_s`, `progress_s`, `revision`,
`checked_at`, `check_ms`, `off_route_m`?, `route`?.

The event stream sends `event: status` (data is a `TripStatus`, `id` is the
revision) now and on every change, `: keep-alive` comments every 15 s,
`event: gone` when the trip expired (plan again), `event: alert` when an alert
about this trip is sent to someone following it (see section 10), and `event: error` with
`{"code": "TRIP_STORE_UNAVAILABLE"}`. Answers: `404` for an unknown trip,
`409 PROPOSAL_GONE` for an old suggestion, `503 TRIP_STORE_UNAVAILABLE` when
Redis is down. Trips live in Redis, so any API process can serve any trip.

## 5. Official road updates (new, staff only)

All need a staff token with the road-update permission.

* `GET /official/road-updates`, `POST /official/road-updates`
  (`RoadUpdateCreate`: `kind`, `cause`, `segments`, `starts_at`?,
  `expected_end_at`?, `allowed_vehicles`?, `slowdown_factor`?, `note`?,
  `municipality_id`?).
* `PATCH /official/road-updates/{id}` (`RoadUpdateEdit`, with the current
  `version`; a stale version gets `409 CHANGED_SINCE_LOADED`).
* `POST /official/road-updates/{id}/end` (`{"version", "reason"?}`) and
  `/extend` (`{"version", "expected_end_at", "reason"?}`).
* `GET /official/road-updates/{id}/history`.
* `POST /official/road-updates/select` (`{"point"}` or `{"start", "end"}`): finds
  the stretches to close from a tap or two taps on the map.

Public, no sign-in: `GET /road-updates/public?planned_within_hours=N` (what is
closed or slowed now, and what is planned).

## 6. Places (new, public)

`GET /places/search?q=&lat=&lon=&limit=`, `GET /places/nearest?lat=&lon=`,
`GET /places/status`.

## 7. Replay (new, public)

`POST /replay` plays timed events and returns what the system would have said
at each moment. Nothing is stored and nothing live changes.

```json
{
  "events": [
    {"at": "2026-07-10T06:00:00Z", "type": "RAINFALL", "stretch_ids": ["osm:..."],
     "mm_per_hour": 20, "until": "2026-07-10T07:30:00Z"},
    {"at": "2026-07-10T06:30:00Z", "type": "REPORT", "stretch_id": "osm:...",
     "condition": "IMPASSABLE", "reporter": "asha"},
    {"at": "2026-07-10T07:00:00Z", "type": "CLOSURE", "stretch_id": "osm:...",
     "until": "2026-07-10T09:00:00Z"},
    {"at": "2026-07-10T07:05:00Z", "type": "PHOTO", "stretch_id": "osm:...",
     "condition": "DANGEROUS", "confidence": 0.8}
  ],
  "sample_minutes": 30,
  "trip": {"origin": {"lat": 27.7, "lon": 85.30}, "destination": {"lat": 27.7, "lon": 85.31}},
  "risk_rows": [{"road_stretch_id": "osm:...", "risk": 0.9, "confidence": 0.9,
                 "assessed": true, "assessed_at": "2026-07-10T00:00:00Z"}]
}
```

The answer has `simulated: true`, `notice`, `rain_model`, `frames` and
`summary`. Each frame has `at`, `events` (positions in the request), `changed`,
`stretches` (`status`, `confidence`, `reasons`, and `rain` with
`mm_last_3h`, `mm_last_24h`, `risk_scale`, `risk_scale_kind` and `available`)
and, with a trip, `route`. `rain_model` has `heuristic` and
`reporting_rate_thresholds_mm` (it replaced `full_effect_mm`).
`rain_model` explains the rules: the risk table's `risk` is a relative
percentile index, not a probability; its confidence is capped at 0.65; rows with
`assessed: false` carry no signal; and its weight is multiplied by
`min(1, max(rain_3h / 30 mm, rain_24h / 50 mm))` (a reporting-rate heuristic: flood reports rise past those totals; not a flood probability), so with no rain it has no
effect. Rainfall alone never becomes risk. `risk_rows` is optional; without it
the server's risk table is used. Limits: 500 events, 200 frames, 7 days.

### Replay scenarios (new, public)

`GET /replay/scenarios` lists ready-made scenarios; `POST /replay/scenarios/{name}`
(`{"sample_minutes"?, "without_trip"?}`) plays one on the server's map and returns the
usual replay answer plus `scenario` (sources, synthetic notice, the places it snapped and
those off the map, and the rain it used). Simulated: nothing is stored. See
[`docs/demo-replay.md`](demo-replay.md) for the 27–29 September 2024 floods.

Changed (PR #11 follow-up):

* `CLOSURE` events take `official_kind`: `CLOSED` (default, a closure order),
  `REPORTED_IMPASSABLE` (an official said the road couldn't be used: blocked) or
  `DISRUPTED` (an official reported disruption: CAUTION, slower, not closed).
* `scenario.placed[]` items have `kind` `OFFICIAL_REPORT`, `PRESS_REPORT` or
  `SYNTHETIC_REPORT`; official ones carry `official_kind`, `official_source`, `summary`,
  `sources[]`, `placement` (`named` or `inferred`), `placement_note`, `inside_default_area`
  and, for road-wide items, `stretch_ids[]`.
* New `scenario.counts` (`official_reports`, `official_inside_default_area`,
  `closure_orders_inside_default_area`, `inferred_placements_inside_default_area`,
  `press_reports`, `press_inside_default_area`) and `scenario.trip_check`
  (`crosses_affected_road`, `affected_stretches_on_route`, `places_on_route`).
* A press report is a `REPORT` with reporter `press:<id>`: one unofficial voice.

## 8. Report pipeline (new and changed, mostly staff)

* `POST /incidents/{id}/resolution`: the body now **requires**
  `after_photo_media_asset_id` (an uploaded photo of the fixed problem).

```json
Before: {"resolution_type": "CLEARED", "notes": "Drain cleared"}
After:  {"resolution_type": "CLEARED", "notes": "Drain cleared",
         "after_photo_media_asset_id": "8a1c..."}
```

* `POST /incidents/{id}/start-work` (`{"notes"?}`).
* New: `GET /incidents/{id}/after-photo` gives a short-lived signed link to the
  after-photo: `{"media_asset_id", "url", "expires_at", "mime_type",
  "resolved_at"}`. The link works for `AFTER_PHOTO_URL_SECONDS` (default 300);
  ask again for a fresh one. Staff of the incident's municipality and the
  citizens whose reports are part of the incident may see it; anyone else, or an
  incident with no after-photo yet, gets 404.
* `POST /incidents/{id}/reporter-response` (`{"answer": "CONFIRMED" | "NOT_FIXED", "note"?}`): the person
  who reported confirms the fix or reopens it within 7 days.
* `GET` and `POST /incidents/{id}/responsible-office` (`{"office", "reason"}`).
* `GET /incidents/{id}/complaint?office=`: complaint text in Nepali and English.
* `GET /duplicates`, `POST /duplicates/{id}/merge` (`{"target_incident_id",
  "reason"}`), `POST /duplicates/{id}/keep-separate` (`{"reason"}`),
  `POST /duplicates/merges/{merge_id}/undo` (`{"reason"}`), and (new)
  `POST /duplicates/observations/{observation_id}/split` (`{"reason"}`): undoes an
  automatic merge by moving one report onto a new incident of its own (201
  `{"observation_id", "from_incident_id", "new_incident_id", "from_report_count"}`;
  409 for an incident's only report or a closed incident).
* Merging: reports of the same category become one incident (with
  `observation_count` as the report count) within `merge_time_window` (48 h) and a
  per-kind distance (`merge_distance_point_m` 5, `merge_distance_object_m` 15,
  `merge_distance_area_m` 40), all in `rules.Params`. Point problems also need a
  matching road or photo, or a learned matcher's score (`DUPLICATE_MATCHER`, none by
  default); anything uncertain goes to `GET /duplicates`.
* Report-text matcher (new, off by default):
  `DUPLICATE_MATCHER=app.duplicates.text_matcher:TextMatcher` compares report texts
  with a multilingual sentence model (`DUPLICATE_TEXT_MODEL`, default
  `intfloat/multilingual-e5-small`, Nepali and English; needs the optional
  `duplicate-text` extra; downloaded at runtime, never in git) and combines it with
  the photo-similarity score when there is one. Text alone scores at most 0.79, under
  fusion's 0.80 corroboration level, so it never stands in for a matching road or
  photo and never merges on its own. `DUPLICATE_TEXT_THRESHOLD` (0.88, not yet
  calibrated on the model) is the raw cosine that counts as similar;
  `scripts/eval_duplicate_matcher.py` measures precision and recall on
  `evaluation/duplicates/pairs_synthetic.jsonl` (60 synthetic pairs). A merge's
  `factors.similarity_source` says `matcher:text:<model>@<threshold>` when it was used
  (with `+image` when a photo score was folded in). The pipeline gives it the new
  report's description and the incident's three latest report descriptions. A photo
  score of 0.80 or more still corroborates on its own.
* Responsible office: a ward problem names its ward (`"Ward Office, ward 5"`), from
  the ward boundary in the incident's own municipality; if the municipality's wards
  are loaded and none contains it, the municipal office takes it. An office an official
  chose that is no longer listed falls back to the suggestion, and `basis` says so; a
  category with no rule goes to the municipal office.
* Public, no sign-in: `GET /public/wards/scoreboard?municipality=`, and Open311
  GeoReport v2 at `GET /open311/v2/services.json`, `GET /open311/v2/requests.json`
  and `GET /open311/v2/requests/{id}.json`.

### Photo uploads (changed)

`POST /media/uploads` still takes `{"mime_type", "size_bytes", "integrity_sha256"}` and
refuses more than `MAX_UPLOAD_BYTES` (413) or another type than JPEG, PNG or MP4 (415).
The PUT link it returns now signs both `Content-Type` and `Content-Length`: upload
exactly `required_content_length` bytes with `required_content_type`, or the storage
answers 403. Then call **`POST /media/uploads/{id}/complete`** (new, signed in):

* `200 {"media_asset_id", "state": "UPLOADED", "reason": null}` when the stored file
  matches;
* `409 NOT_UPLOADED` when nothing has arrived yet;
* `422 UPLOAD_REJECTED` with `reason` (`TOO_LARGE`, `SIZE_MISMATCH`, `TYPE_MISMATCH`,
  `CONTENT_NOT_JPEG`/`PNG`/`MP4`) when it doesn't; the file is deleted.

`POST /observations` refuses a rejected photo (`422 UPLOAD_REJECTED`). A photo not yet
checked is still accepted, so older app versions keep working.

### Open311 GeoReport v2 (read-only, public)

Under `/open311/v2`, JSON only, no sign-in, no `POST`:

| Endpoint | Answer |
| --- | --- |
| `GET /discovery.json` | the Open311 discovery document (specification, URL, formats) |
| `GET /services.json` | one service per incident category (`metadata: false`) |
| `GET /services/{service_code}.json` | `{"service_code", "attributes": []}` |
| `GET /requests.json?service_request_id=&service_code=&status=&start_date=&end_date=` | public incidents, newest first, at most 1000, last 90 days by default |
| `GET /requests/{service_request_id}.json` | one public incident, as a one-item list |

Every call accepts `jurisdiction_id` (a municipality code); an unknown one is a 404.
Only incidents on the public map are listed, and only public fields: the category,
status, a generated description with the report count, the office an official chose
(never a draft suggestion), times and position. No reporter, text a person wrote,
photo or staff name is shown. Errors use the GeoReport form,
`[{"code": 400, "description": "..."}]` (changed from `{"detail": ...}`); a malformed
or private request id is a 404.

## 9. Removed

No endpoint was removed. Removed inputs: the four `X-Civix-*` headers, and
`source_type` and `confidence` in `POST /routing/evidence`.

## 10. Alerts (new)

Signed-in people follow a saved area or a planned trip and get an alert when a road
there **changes to** `LIKELY_BLOCKED` (citizen reports) or `CLOSED` (official), or when
rain passes a reporting-rate threshold from `rules.Params` (30 mm in 3 h, 50 mm in
24 h: a heuristic, not a flood forecast). Text comes in English and Nepali from fixed
templates. The same news reaches a person at most once per quiet period (2 h), and
at most 6 alerts an hour are sent live or to the phone; the rest are listed with
`delivery: "RATE_LIMITED"`.

| Endpoint | Body | Answer |
| --- | --- | --- |
| `POST /alerts/subscriptions` | area: `{"kind": "AREA", "name", "latitude", "longitude", "radius_m"}` (50 to 3000 m); trip: `{"kind": "TRIP", "name", "trip_id"}` (the route `id`); planned trip: `{"kind": "PLANNED", "name", "plan": {"origin", "destination", "vehicle"?, "mode"?, "departs_at": "HH:MM", "days"?, "before_minutes"?, "after_minutes"?}}`; `expires_at`? | `201` subscription; `404` unknown trip, `409 TOO_MANY_SUBSCRIPTIONS` (20), `422 NO_ROADS`, `422` with a routing code when the planned trip has no route |
| `GET /alerts/subscriptions` | | the active ones |
| `DELETE /alerts/subscriptions/{id}` | | `204` (past alerts stay listed) |
| `GET /alerts?unread_only=&limit=&before=` | | `{"unread", "alerts": [Alert]}`, newest first |
| `POST /alerts/{id}/read`, `POST /alerts/read-all` | | the alert / `{"marked"}` |
| `POST /alerts/devices` | `{"token": "ExponentPushToken[...]", "platform"?: "ios" \| "android" \| "web" \| "unknown", "language"?: "en" \| "ne"}` | `201` device (`id`, `token_hint` with the last 4 characters only, `platform`, `language`, times); `409 TOO_MANY_DEVICES` (10); `422` not an Expo token |
| `GET /alerts/devices` | | `{"push_provider", "devices": [...]}` |
| `POST /alerts/devices/remove` | `{"token"}` | `204` (only your own phone) |
| `GET /alerts/events` | `Authorization` header | Server-Sent Events: `event: ready`, then `event: alert` (data is an `Alert`, `id` its id), keep-alives every 15 s |
| `GET /alerts/cap.xml` | public | Atom feed of CAP 1.2 messages, **official alerts only** |
| `GET /alerts/cap/{identifier}.xml` | public | one CAP 1.2 message (`application/cap+xml`) |

`Alert`: `id`, `kind` (`ROAD_STATUS`, `RAIN`), `status` (`CLOSED`, `LIKELY_BLOCKED`,
null for rain), `source` (`OFFICIAL`, `CITIZEN_REPORTS`, `RAIN_HEURISTIC`),
`stretch_id`, `subscription_id`, `title` and `body` (each `{"en", "ne"}`), `data`,
`delivery`, `push_status`, `created_at`, `read_at`.

### Planned trips (new)

A planned trip (`kind: "PLANNED"`) is a trip taken at a usual local time. Its normal
route is planned once on save; the subscription now shows `plan` with
`normal_duration_seconds` and `normal_distance_m` added. From `before_minutes` (60)
before the usual departure to `after_minutes` (30) after it, a road on that route that
is `CLOSED` or `LIKELY_BLOCKED` sends one alert per departure and status (same quiet
period and hourly limit). Its `data` adds `trip: "PLANNED"`, `departs_at`,
`affected_stretches`, `normal_duration_seconds`, `reroute_duration_seconds`,
`delay_seconds` and `reroute_found`. Planned trips don't expire. Details in
[`docs/alerts.md`](alerts.md).

A trip subscription stops after 24 hours unless `expires_at` says otherwise. The
CAP feed holds published incident alerts and official road closures in effect, with
public fields only (no staff names or notes); citizen verdicts, photo AI and rain
never appear in it. Phone push is off by default; `CIVIX_PUSH=expo` sends through
Expo to the phones registered with `/alerts/devices` (`log` writes to the log). An
alert's `push_status` is then `SENT`, `NO_DEVICE` or `FAILED`.

## 11. City overview (new, public)

`GET /overview` is one public, read-only answer for the city map's home screen. It
needs no sign-in, carries no personal data, and is the same for everyone, so it is
sent with `Cache-Control: public, max-age=60` and cached on the server for 60 s per
filter.

| Query | Default | Meaning |
| --- | --- | --- |
| `category` | all | one incident category, for the heatmap and the area counts |
| `window` | `7d` | `24h`, `7d` or `30d`: heatmap incidents last seen within this time |
| `include_layer` | `true` | `false` leaves out the GeoJSON layer of roads (smaller answer) |

The answer has these parts:

- **`heatmap`**: open public incidents (not private, suppressed, resolved or
  dismissed) counted on a fixed grid of about 350 m (`cell_m`). Each cell gives its
  own centre and bounds, `count`, `by_category` and `intensity` (0 to 1, log-scaled
  against the busiest cell). A cell with fewer than 3 incidents is left out
  (`min_cell_count`, `hidden_cells`). No incident id, location, text or reporter is
  ever returned, and the caller can't change the grid.
- **`roads`**: `statuses` gives `count` and `km` for `CLOSED` (active official
  closure), `RESTRICTED` (other active official update), `LIKELY_BLOCKED` and
  `CAUTION` (the newest road-evidence verdict, if under 6 h old), and `FLOOD_PRONE`
  (risk-table percentile 80 or more; a relative ranking, not a flood probability),
  with `raining_count`, `raining_km` and `rain_weighted_km` scaled by live rain.
  `layer` is a GeoJSON FeatureCollection of the roads that are not OK, worst first,
  at most 2,000 lines of at most 25 points; a flood-prone road is on it only while
  it is raining on it. Without the imported road network, `km` and `layer` are null.
- **`warnings`**: `scheduled_closures` (official closures that start within the next
  72 h, with road names, cause, times and geometry, and no staff note or name),
  `official_alerts` (published, unexpired alerts), and `rain_forecast`: the next
  24 h of Open-Meteo forecast for each rain-grid cell, listing cells at or above
  30 mm in 3 h or 50 mm in 24 h as "forecast rain above reporting threshold". These
  are reporting-rate thresholds, not flood predictions. When the forecast feed is
  down, `available` is false, `message` says so, and no rain warnings are listed.
- **`areas`**: per municipality, and per ward where wards are loaded: open incidents
  by category, roads not OK by status, and active warnings (official alerts,
  scheduled closures, forecast rain cells). Roads and forecast cells are placed by
  the loaded boundaries; anything outside every boundary is in a last entry with
  `municipality: null`.
- **`generated_at`** and **`sources`**: when incidents, road verdicts, official road
  updates and alerts last changed, whether live rain and the forecast are available
  and when they were last fetched, which risk table is loaded, and the road map's
  import version.

New settings: `RAIN_FORECAST_URL`, `RAIN_FORECAST_CACHE_MINUTES` (30),
`RAIN_FORECAST_TIMEOUT_SECONDS`, `OVERVIEW_CACHE_SECONDS` (60) and
`OVERVIEW_HEATMAP_CELL_M` (350).

## 12. Report categories (changed)

Reports now use six categories, the same six the photo classifier predicts, in this
order: `road_damage`, `garbage`, `illegal_dumping`, `waterlogging`, `obstruction`
(fallen trees, construction material, debris) and `other`.

- **Requests.** `category_suggested` on a report and `category_correction` on a
  review take one of the six (`"garbage"`), and still take the older names
  (`"FALLEN_TREE"`), so older app builds keep working. A report category is stored
  as `ROAD_DAMAGE`, `GARBAGE` (new), `ILLEGAL_DUMPING`, `WATERLOGGING`,
  `ROAD_OBSTRUCTION` or `OTHER`.
- **Answers.** Incidents keep their stored `category`, and public incidents and
  "my reports" add `report_category` (one of the six). Every older category maps to
  one: pothole, sinkhole and infrastructure damage are `road_damage`; flood is
  `waterlogging`; fallen tree, construction disruption and landslide are
  `obstruction`; utility disruption is `other`.
- **Photo AI.** Contract 2.0 predicts one of the six, in that class order. Details in
  [`docs/photo-ai.md`](photo-ai.md).
- **Database.** Migration `0015_garbage_category` adds `GARBAGE`. No row is changed.

## 13. Municipalities and boundaries (new)

`GET /municipalities` (public, cached 5 minutes) lists every municipality by name:
`{"code", "name", "name_ne", "boundary_loaded", "wards"}`. A sign-up form shows `name` and sends
`code` as `municipality_code` to `POST /auth/register`.

Boundaries are loaded by `scripts/import_boundaries.py <file>` (see
`app/boundaries/loader.py`), from OSM XML with `boundary=administrative` relations
(municipalities at `admin_level=7`, wards at `9`, both changeable) or from GeoJSON
features with `kind`, `name` and, for wards, `ward` and `municipality`. It matches
KMC, LMC and BMC by name, adds other municipalities, places each ward in the
municipality it lies in, and replaces geometries on a rerun. With boundaries loaded,
the overview's areas, the ward scoreboard and ward offices place incidents by ward.

The project's OSM extract (`map-data/kathmandu-valley.osm.gz` on `data/osm-map`)
holds roads only and no administrative relations; the valley's boundaries are a
separate file (section 24).

## 14. My account (new, signed in)

| Endpoint | Body | Answer |
| --- | --- | --- |
| `GET /me` | | profile: `id`, `role`, `display_name`, `municipality {code, name}`, `created_at`, `notification_settings` |
| `PATCH /me` | `display_name`?, `language` (`en`/`ne`)?, `municipality_code`? (citizens only) | the profile |
| `GET /me/notification-settings` | | the settings below |
| `PUT /me/notification-settings` | `{"language", "push_enabled", "alerts": {"road_reports", "official", "rain", "report_updates"}, "quiet_hours": {"start": "22:00", "end": "07:00", "allow_official": true} or null, "timezone"}` | the settings |
| `GET /me/places` | | saved places, home and work first |
| `POST /me/places` | `{"name", "kind": "HOME"/"WORK"/"OTHER", "lat", "lon", "address"?}` | `201` the place (at most 20) |
| `PATCH /me/places/{id}`, `DELETE /me/places/{id}` | | the place, `204` |
| `GET /me/export` | | a JSON copy of everything kept about the person |
| `DELETE /me` | `{"password", "confirm": "DELETE MY ACCOUNT"}` | `{"erased": true, counts}`; citizens only |

**Settings and alerts.** A kind turned off is not filed. During quiet hours an alert
is filed and shown in the app and the live stream, but no push is sent
(`push_status: "QUIET_HOURS"`), except official ones when `allow_official` is true.
With push off, `push_status` is `"PUSH_OFF"`. Quiet hours may cross midnight.

**Erasing.** The person's reports stay (incident counts and history don't change)
but lose the link to them, the description, the client id and the raw request. A
photo is deleted, with its stored files, unless an incident that isn't dismissed
still uses it; then it stays without any link to them. Their road reports lose the
reporter, account age, hashes and note (migration `0016_citizen_account` lets the
append-only table blank exactly those). Subscriptions, alerts, phones, saved places,
settings, the sign-in and all sessions are removed, and an audit entry records the
counts. The account stays only as an inactive record with no name or contact. Staff
accounts are removed by an administrator.

## 15. Before and after reporting (new)

| Endpoint | Who | Body or query | Answer |
| --- | --- | --- | --- |
| `GET /reports/similar` | anyone (signed in adds `you_reported`) | `lat`, `lon`, `category`? (report or incident category), `radius_m` (25 to 1000, default 150), `limit` (default 5) | `{"radius_m", "incidents": [{"id", "category", "report_category", "same_category", "distance_m", "status", "report_count", "last_seen_at", "public_media", "you_reported"}], "suggest_me_too"}` |
| `POST /incidents/{id}/me-too` | signed in | `{"latitude"?, "longitude"?, "note"?, "source_id"?}` | `201 {"observation_id", "incident_id", "duplicate": false, "report_count"}`; `200` with `duplicate: true` if this person already reported it |
| `GET /observations/mine/{id}/timeline` | the reporter | | `{"observation_id", "incident_id", "status", "via", "latitude", "longitude", "steps": [...]}` |
| `POST /incidents/{id}/reporter-notes` | staff who verify, assign or resolve | `{"text"}` (1 to 1000 characters) | `201 {"event_id", "reporters_notified"}` |

**Similar.** Only open incidents that are already public are listed (unverified ones
stay private; the server still merges a new report into them). Same category first,
then nearest. `suggest_me_too` is true when one of the same category is listed and
the caller hasn't reported it yet.

**Me too.** Counts as a report of that incident (`report_count` goes up by one), once
per person, whether their earlier report was a full report or a "me too". It is
refused with `404` for an incident that isn't public, `409 INCIDENT_CLOSED` once it is
resolved or dismissed, `422 TOO_FAR` when the given position is more than 1 km away,
and `429` under the usual report limits. Without a position the incident's own
position is used. In `GET /observations/mine` each report now has `"via"`: `"REPORT"`
or `"ME_TOO"`.

**Timeline steps** (`type`, `at`, `status`, plus the fields named): `received`,
`logged` (a new problem), `joined` (others had reported it), `me_too`, `verified`,
`acknowledged`, `assigned`, `work_started`, `resolved` (`note`, `resolution_type`,
`after_photo_recorded`), `confirmed`, `reopened` (`by_reporter`), `rejected` (`note`:
the reason), `note` (`note`: the office's message), `combined` (merged into another
problem; the steps after it are that problem's). Staff names and internal notes are
never shown.

**Notes to reporters.** Each reporter of the incident gets a `REPORT_UPDATE` alert
(`source: "MUNICIPALITY"`, `data: {"incident_id", "event_id", "update": "NOTE"}`) in
`GET /alerts`, the live stream and by push, following their report-update setting
and quiet hours (§14). The note is audit-logged. Migration `0017_report_updates`
allows the new alert kind.

## 16. Staff queue, dashboard, inspector and reject (new)

| Endpoint | Who | Answer |
| --- | --- | --- |
| `GET /staff/queue` | staff (viewer and up) | `{"total", "truncated", "items": [...], "sla_note"}` |
| `GET /staff/dashboard` | staff | summary numbers (below) |
| `GET /incidents/{id}/inspector` | staff | one incident with its reports, photos and AI results |
| `POST /incidents/{id}/reject` | staff who verify or resolve | `{"incident_id", "status": "DISMISSED", "reason_code", "reporters_notified"}` |

**Queue filters:** `status` (repeatable; default every open status), `category`
(repeatable, report or incident category), `ward` (ward code; needs boundaries loaded),
`office`, `team`, `overdue`, `needs_review` (unverified, or waiting for a merge
decision), `sort` (`priority` default, `severity`, `due`, `oldest`, `newest`,
`reports`), `limit`, `offset`. Merged incidents are left out. Each item: `id`,
`category`, `report_category`, `subtype`, `status`, `operational_status`,
`needs_review`, `severity`, `priority`, `confidence`, `report_count`,
`first_seen_at`, `last_seen_at`, `latitude`, `longitude`, `ward {code, name}`, `team`,
`office`, `public_state`, `sla`.

**Service targets (`sla`):** `{"due_at", "target_hours", "source": "ASSIGNMENT" |
"TARGET" | "NONE", "state": "ON_TIME" | "DUE_SOON" | "OVERDUE" | "MET" | "MISSED" | null}`.
The due time is the one given at assignment, otherwise first seen plus the target
for the report category and severity (high 0.7 and up, medium 0.4 and up, low).
Default hours to fix (starting values, not calibrated): road damage 48/168/336,
garbage 24/48/72, illegal dumping 48/96/168, waterlogging 12/24/48, obstruction
6/24/48, other 72/168/336. A municipality can override them in
`configuration.sla_hours`, e.g. `{"garbage": {"high": 12}}`. `DUE_SOON` means a
quarter of the target (at least 2 hours) or less is left.

**Dashboard:** `generated_at`, `open_total`, `open_by_status`, `needs_review`,
`overdue`, `due_soon`, `due_today` (Kathmandu day), `new_24h`, and `last_30_days`:
`resolved`, `sla_met`, `sla_missed`, `hours_to_verify` and `hours_to_resolve`
(`{count, mean, median}`).

**Inspector:** `incident` (as a queue item), `ai` (`predicted_category`,
`confidence`, `agrees_with_category`, `visual_severity`, `analyses`,
`photo_ai_off_reason`), `reports` (each with `observation_id`, `received_at`, `via`,
`source_type`, `reported_category`, `description`, `photos` [`media_asset_id`, `url`,
`mime_type`], `photo_ai`, `ai_analysis` [`predicted_category`, `confidence`,
`visual_severity`, `detections`, `model_version`], `grouping` [`decision`, `score`,
`reasons`, `linked_by_staff`]), `photos_shown`, `duplicate_candidates` (`incident_id`,
`score`, `reasons`, `distance_m`, `signal_count`) and `pending_merge_review`. Photo
links are signed and short-lived, and only roles that may see sensitive evidence
get them (`photos_shown`); others get `url: null`.

**Reject:** body `{"reason_code", "reason"}`. Codes: `DUPLICATE`, `NOT_A_PROBLEM`,
`ALREADY_FIXED`, `OUTSIDE_AREA`, `NOT_OUR_RESPONSIBILITY`, `INSUFFICIENT_INFORMATION`,
`ABUSIVE_OR_SPAM`, `OTHER`. The reason (5 to 1000 characters) is what reporters are
told. The incident becomes `DISMISSED`, is hidden from the public map
(`SUPPRESSED`), and every reporter gets a `REPORT_UPDATE` alert (`data.update:
"REJECTED"`) with the code's label and the reason in English and Nepali. Their
timeline shows a `rejected` step with `note` and `reason_code`. Audit-logged.
`409` if it is already resolved, dismissed or merged.

## 17. Staff live stream (new)

| Endpoint | Who | Answer |
| --- | --- | --- |
| `GET /staff/events` | staff (viewer and up) | Server-Sent Events |
| `GET /staff/events/recent` | staff | `{"cursor", "events": [{"event", "data"}]}` |

Query: `ward` (a ward code) or `bbox` (`west,south,east,north`) to narrow the area;
`max_seconds` (1 to 3600, default 3600) ends the stream, and the client reconnects.
Staff see their own municipality; an administrator with none sees all. The stream
starts with `ready` (`{"cursor"}`), sends `: keep-alive` comments when quiet, and
sets each event's `id` to a cursor: reconnect with `Last-Event-ID` to carry on
without gaps. `recent` takes `after=<cursor>` (without it, the last 15 minutes) and
returns the next cursor, for a client that polls instead.

Events and their `data`:

- `incident.created`, `incident.reported` (another report joined), `incident.status`
  (verified, acknowledged, assigned, work started, reopened, confirmed),
  `incident.merged`, `incident.closed` (resolved or rejected), `incident.updated`
  (anything else): `{"event_id", "type", "at", "previous_state", "new_state",
  "details": {"target_incident_id", "source_incident_id", "reason_code", "team",
  "due_at", "outcome"} (when present), "incident": {"id", "category",
  "report_category", "status", "operational_status", "public_state", "severity",
  "priority", "report_count", "latitude", "longitude", "ward_id", "team"}}`. No staff
  names, notes or reporter details; open the inspector for those.
- `closure.created`, `closure.edited`, `closure.ended_early`, `closure.extended`:
  `{"road_event_id", "action", "at", "road_update": {"id", "kind", "cause",
  "road_names", "starts_at", "expected_end_at", "ended_at"}}`.

The stream reads the incident and closure history tables every 2 seconds, so every
change shows up whichever screen made it.

## 18. Staff "clear" override and road evidence (new)

| Endpoint | Who | Body or query | Answer |
| --- | --- | --- | --- |
| `POST /official/road-clearances` | staff who manage road updates | `{"stretch_ids": [...] (1 to 20), "reason" (5 to 500 characters), "hours" (up to 72) or "expires_at", "checked_at"? (default now, at most 2 hours ago)}` | `201 {"clearances": [{"clearance", "before", "after"}]}` |
| `GET /official/road-clearances` | staff | `active_only` (default true), `stretch_id`, `limit` | list of clearances |
| `POST /official/road-clearances/{id}/end` | staff who manage road updates | `{"reason"?}` | `{"clearance", "after"}` |
| `GET /official/roads/{stretch_id}/evidence` | staff | | the verdict and each report behind it |

A clearance is `{"id", "road_stretch_id", "reason", "checked_at", "expires_at",
"ended_at", "end_reason", "active", "created_at"}`; `before` and `after` are
`{"status", "confidence", "reasons"}`.

**What a clearance does.** Until it expires or is ended, reports and photo results
from before `checked_at`, and the risk table, are set aside: the stretch reads `OPEN`
(confidence 0.9) with the first reason `STAFF_CHECKED_CLEAR` (its `text` includes
the staff reason, its `ref` is the clearance id), and routing drops the reported
slowdown. Reports made after the check still count: two new independent "blocked"
reports make it `LIKELY_BLOCKED` again, with a `CLEAR_SUPERSEDED` reason. An official
closure or restriction still wins, so creating a clearance on such a stretch is
refused with `409 OFFICIAL_UPDATE_APPLIES` (end or edit the official update instead).
Every create and end is audit-logged. The public assessment
(`GET /routing/stretches/{id}/assessment`) shows the reason, so write it for the
public.

**Evidence detail.** `{"road_stretch_id", "computed_at", "verdict", "inputs",
"official_updates": [{"update_id", "kind", "cause", "blocked"}], "clearance",
"items", "window_hours"}`. Each item: `id`, `kind` (`CITIZEN_REPORT` or
`PHOTO_MODEL`), `condition`, `observed_at`, `age_minutes`, `signed_in`,
`account_age_days`, `photo_confidence`, `has_photo`, `observation_id`, `counted`,
`weight` (its weight in the verdict now), `reason_code`, and `not_counted_because`:
`BEFORE_STAFF_CHECK`, `OFFICIAL_UPDATE_DECIDES`, `NOT_SIGNED_IN`,
`NEWER_REPORT_FROM_SAME_ACCOUNT` or `SAME_SOURCE_OR_TOO_WEAK`. Reporters are never
identified; network and device hashes are not shown.

## 19. Official area alerts (new)

| Endpoint | Who | Answer |
| --- | --- | --- |
| `POST /official/area-alerts` | composers (manage road updates or approve alerts) | `201` the alert, as a `DRAFT` |
| `POST /official/area-alerts/preview` | composers | `{"cap_xml", "identifier", "reach"}` for an unsaved body |
| `GET /official/area-alerts` (`status` repeatable, `limit`), `GET /official/area-alerts/{id}` | composers | alerts |
| `GET /official/area-alerts/{id}/preview` | composers | `{"cap_xml", "identifier", "reach"}` |
| `PATCH /official/area-alerts/{id}` | composers; approvers for sent or scheduled ones | the alert |
| `POST /official/area-alerts/{id}/send` | approvers (supervisor, admin) | `{"send_at"?}`: later than now schedules it, otherwise it goes now |
| `POST /official/area-alerts/{id}/end` | approvers | `{"reason"}`: ends a live alert, cancels a scheduled one |
| `POST /incidents/{id}/area-alert` | composers | `201` a `DRAFT` around the incident (`radius_m` default 500, `hours` default 24) |
| `POST /incidents/{id}/closure-draft` | composers | `{"incident_id", "road_update", "distance_m", "submit_to", "note"}`; nothing is created |
| `GET /alerts/official` | anyone | area alerts in force (cacheable 60 s) |

**Body:** `{"area": {"kind": "RADIUS", "lat", "lon", "radius_m" (50 to 20000), "name"?}
| {"kind": "WARD", "ward": "<code>"} | {"kind": "POLYGON", "coordinates": [[lon, lat], ...]
(3 to 200 points, valid, at most 1500 km²)}, "text": {"en": {"headline", "body"}, "ne":
{"headline", "body"}} (both required; headline 3 to 160, body 3 to 1000), "category"
(CAP: Safety, Met, Transport, Health, Env, Infra, Other), "severity" (Minor, Moderate,
Severe, Extreme), "urgency" (Immediate, Expected, Future), "expires_at" (at most 7 days
after sending), "send_at"?, "incident_id"?}`.

**Alert:** `{"id", "status" (DRAFT, SCHEDULED, SENT, ENDED, CANCELLED), "live",
"version", "incident_id", "area": {"kind", "name", "ward_id", "lat", "lon", "radius_m",
"geometry" (GeoJSON)}, "text", "category", "severity", "urgency", "send_at", "sent_at",
"expires_at", "ended_at", "end_reason", "delivery", "created_at", "updated_at"}`.
`delivery` after sending: `{"at", "version", "people", "filed", "official_alerts_off"}`.

**Reach:** `{"people", "people_with_push", "official_alerts_off", "will_receive"}`: the
people whose AREA subscription overlaps the area right now, each counted once. Trip
subscriptions are not matched by area.

**Delivery:** each reached person gets one `OFFICIAL` alert (`source: "OFFICIAL"`,
`data: {"area_alert_id", "version", "severity", "expires_at", "incident_id"}`) in
`GET /alerts`, the live stream and by push. Someone who turned official alerts off
gets nothing; quiet hours let it through unless they chose otherwise. The hourly limit
doesn't apply. Scheduled alerts go out with the alert job (every
`ALERTS_POLL_SECONDS`).

**Editing:** drafts and scheduled alerts can change anything. A sent alert can change
its text, category, severity, urgency and expiry (its area and send time stay; end it
and send a new one instead). Each edit of a sent alert is a new `version` with a new
CAP identifier; `notify_again: true` also sends the new version.

**CAP:** live area alerts are in `GET /alerts/cap.xml` and
`GET /alerts/cap/civix-area-<id>-v<version>.xml`, with an English and a Nepali `info`,
a `circle` for a radius or a `polygon` otherwise. Ended ones leave the feed.

**Closure draft:** a body for `POST /official/road-updates` on the road nearest the
incident: `CLOSED` for a severe obstruction or waterlogging, otherwise `SLOW` (×1.5),
with a cause, a 24-hour window and a short note. It is only a suggestion: staff check
the road and send it themselves. `409 NO_ROAD_NEARBY` when no mapped road is close.

Every create, edit, schedule, send and end is audit-logged. Migration
`0019_area_alerts` adds the table and the `OFFICIAL` alert kind.

## 20. Analytics (new)

`GET /staff/analytics` (staff, viewer and up; their own municipality, an
administrator with none sees all). Query: `from` and `to` (times with a zone; default
the last 30 days, at most 366), `bucket` (`day` or `week`, Kathmandu days, weeks from
Sunday), `category` (repeatable), `ward` (a code), `top_roads` (default 10),
`format` (`json` or `csv`) and, for CSV, `section`.

JSON:

- `window`: `{"from", "to", "bucket", "time_zone"}`.
- `summary`: `reported`, `resolved`, `dismissed` (in the window), `open_now`,
  `overdue_now`, `median_hours_to_resolve`, `sla_met`, `sla_missed`, `sla_met_share`.
- `by_category` and `by_ward` (`ward_code`, `ward`; `unplaced` until boundaries are
  loaded): `reported`, `resolved`, `dismissed`, `open`, `overdue_now`.
- `over_time`: `[{"period": "2026-12-20", "reported", "resolved"}]`, every period
  in the window.
- `resolution`: per category `resolved`, `median_hours`, `p90_hours`, `mean_hours`
  (first seen to resolved).
- `sla`: per category `met`, `missed` (service targets as in §16).
- `worst_roads`: `by_reports` (`road_stretch_id`, `reports`, `signed_in_reporters`)
  and `by_hours_flagged` (`road_stretch_id`, `hours_flagged`, `worst_status`): hours
  each stretch spent CLOSED, LIKELY_BLOCKED or CAUTION in the window. Road figures
  cover the whole map, because road reports aren't tied to a municipality.

CSV sections: `by_category`, `by_ward`, `over_time`, `resolution`, `sla`,
`worst_roads_reports`, `worst_roads_hours`. The answer is a `text/csv` attachment.

Counts are of incidents (one problem however many people reported it); merged
incidents are left out.

## 21. Administration (new, SYSTEM_ADMIN only)

Every route under `/admin` answers `403` to anyone but a system administrator, and
every change is audit-logged.

**Staff and roles**

| Endpoint | Body or query | Answer |
| --- | --- | --- |
| `GET /admin/staff` | `role`, `municipality_code`, `active`, `limit` | staff accounts |
| `POST /admin/staff` | `{"username", "role", "municipality_code"?, "display_name"?}` | `201` the account plus `temporary_password` |
| `PATCH /admin/staff/{id}` | `{"role"?, "municipality_code"?, "display_name"?, "active"?, "reason"?}` | the account |
| `POST /admin/staff/{id}/reset-password` | | `{"id", "username", "temporary_password"}` |

An account: `{"id", "username", "display_name", "role", "municipality": {"code",
"name"}, "active", "locked_until", "last_sign_in_at", "created_at"}`. The temporary
password is shown once and never stored in plain text or logged; give it to the
person over a safe channel. Deactivating or resetting ends every session of that
person. An administrator can't change their own role or deactivate themselves;
staff can't be made citizens; municipal staff need a municipality. Staff sign-ins
are now audited too (`auth.sign_in`).

**Municipalities, offices, service targets, wards**

| Endpoint | Body | Answer |
| --- | --- | --- |
| `GET /admin/municipalities` | | `[{"id", "code", "name", "boundary_loaded", "wards"}]` |
| `GET /admin/municipalities/{code}/offices` | | `{"offices": [{"key", "name_en", "name_ne"}], "categories", "road_classes", "overrides"}` |
| `PUT /admin/municipalities/{code}/offices` | `{"offices": {"WARD_OFFICE": {"name_en", "name_ne"}}, "categories": {"ILLEGAL_DUMPING": "MUNICIPALITY"}, "road_classes": {"primary": "DEPARTMENT_OF_ROADS"}, "reason"?}` | the same as GET |
| `GET /admin/municipalities/{code}/sla` | | `{"hours", "overrides", "defaults"}` |
| `PUT /admin/municipalities/{code}/sla` | `{"hours": {"garbage": {"high": 12}}, "reason"?}` (1 to 2160 hours) | the same as GET |
| `GET /admin/municipalities/{code}/wards` | | `[{"id", "code", "name", "area_km2", "source_version"}]` |
| `POST /admin/boundaries/import` | `{"geojson": FeatureCollection, "source_version", "dry_run"?}` | counts read, and added, updated and unplaced |

Office keys: `WARD_OFFICE`, `MUNICIPALITY`, `DEPARTMENT_OF_ROADS`, `WATER_UTILITY`,
`ELECTRICITY_AUTHORITY`. The GeoJSON features need `kind` (`municipality` or
`ward`), `name`, and for wards `ward` (number) and `municipality` (code or name),
as for `scripts/import_boundaries.py` (§13).

**Rules**

| Endpoint | Body | Answer |
| --- | --- | --- |
| `GET /admin/rules` | | `{"version", "editable": {name: {"value", "default", "unit", "min", "max", "changed", "description"}}, "fixed", "note"}` |
| `PUT /admin/rules` | `{"values": {"block_threshold": 0.6}, "reason"}` | the same, with the new `version` |
| `GET /admin/rules/history` | `limit` | `[{"version", "values", "reason", "created_by", "created_at"}]` |

Editable (in the units shown): `citizen_half_life`, `photo_half_life` (minutes),
`max_age`, `new_account_age` (hours), `block_threshold`, `caution_threshold`,
`new_account_factor` (shares), `likely_blocked_time_factor`, `caution_time_factor`
(factors), `report_snap_max_m` (metres), `alert_quiet_period` (minutes),
`alert_user_hourly_limit` (count). The caution threshold must stay below the
block threshold, and the caution slowdown at or below the blocked one. Fixed:
two independent citizens for LIKELY_BLOCKED, the photo cap, the risk-table caps
and the most a reported verdict can slow a road. A change applies at once in this
process, and other processes pick it up within 30 seconds (the alert job on its
next run). Migration `0020_rule_sets`.

**Audit**

`GET /admin/audit`: `actor` (user id), `action` (a prefix, e.g. `incident.` or
`admin.`), `resource_type`, `resource_id`, `from`, `to` (default the last 30
days), `limit`, `offset`, `format` (`json` or `csv`). JSON: `{"from", "to",
"count", "entries": [{"at", "source", "actor_user_id", "actor_username",
"action", "resource_type", "resource_id", "previous", "new", "reason"}]}`, newest
first, from the audit log and the road update history (`source:
"road_update_events"`, actions `road_update.created`, `.edited`, `.ended_early`,
`.extended`).

## 22. Help and about content (new)

| Endpoint | Who | Answer |
| --- | --- | --- |
| `GET /content` | anyone | `[{"key", "version", "title": {"en", "ne"}, "updated_at"}]` |
| `GET /content/{key}` | anyone | `{"key", "version", "updated_at", "en": {"title", "sections": [{"id", "heading", "body"}]}, "ne": {...}}`; `lang=en` or `ne` for one language |
| `PUT /admin/content/{key}` | administrators | `{"en", "ne", "reason"?}` (same section ids in the same order) |
| `POST /admin/content/{key}/reset` | administrators | back to the default text, as a new version |
| `GET /admin/content/{key}/history` | administrators | versions, newest first |

Pages: `help` (reporting, Me too, road colours, alerts and quiet hours, if sending
fails, using the app without an account, deleting the account) and `about` (what
the app is, how AI is used, what it is not, including emergency numbers, and data
credits). `version` 0 means the default text, which matches what the backend does
today. The Nepali default text is a first translation and should be checked by a
native speaker. Answers are cacheable for 5 minutes and carry an `ETag`
(`"help-v3"`). Section bodies are plain text. Edits are audit-logged
(`admin.content.edit`, `admin.content.reset`). Migration `0021_content_pages`.

## 23. Public incident drill-down (new)

| Endpoint | Who | Answer |
| --- | --- | --- |
| `GET /public/incidents?bbox=west,south,east,north` | anyone | incidents in view at street zoom |
| `GET /public/incidents/{id}` | anyone | one incident's public page |
| `POST /incidents/{id}/photos/{media_asset_id}/visibility` | staff who may see evidence and verify or publish | `{"public": true or false, "reason"?}` → `{"media_asset_id", "shown_publicly"}` |

**List.** Query: `bbox`, `category` (repeatable), `window` (`24h`, `7d`, `30d`
default, `90d`: updated within it, or still open). Only for a box at most 2 km wide
and tall: a larger one answers `{"too_large": true, "max_box_m": 2000, "use_instead":
"/public/map/heatmap", "message", "incidents": []}`, so the client shows the heatmap.
Otherwise `{"too_large": false, "window", "count", "incidents": [{"id", "category",
"report_category", "latitude", "longitude", "status", "report_count",
"severity_band" (high, medium, low, unknown), "last_update"}]}`. Positions are
rounded to about 50 m. Cacheable for 60 s.

**Detail.** `{"id", "category", "report_category", "place_name" (nearest named
place, else the road's name, else null), "latitude", "longitude" (rounded),
"first_reported_at", "report_count", "status", "severity_band", "timeline":
[{"step", "at"}], "responsible_office": {"name", "confirmed"} (confirmed is false
for the system's draft suggestion), "due_at" (from the latest assignment, until
fixed), "public_notes": [{"at", "text"}], "photos": [{"id", "url", "expires_at",
"mime_type"}], "after_photo": {"url", "expires_at"} (once resolved), "summary":
{"kind": "auto-summary", "text"}}`. Timeline steps: `reported`, `combined`,
`verified`, `acknowledged`, `assigned`, `work_started`, `resolved`,
`confirmed_by_reporter`, `reopened`. The summary is built from these fields by a
template, e.g. "Road damage near Thamel Chowk was first reported on 20 Dec 2026 and
has 3 reports. It has been assigned to a team by the Municipal Office, with a target
date of 26 Dec 2026." Hidden and dismissed incidents answer `404`.

**Never shown publicly:** who reported, what they wrote, report or observation ids,
team names, assignment notes, notes not marked public, and photos staff didn't mark
public. Photo links are signed and last 5 minutes.

**Photos and notes for staff.** Report photos are hidden until staff with access to
evidence and the right to verify or publish mark one public (check it for faces and
number plates first); each change is audit-logged, and the inspector shows
`shown_publicly` on each photo. The same approved photos now fill `public_media`
in `/public/nearby`, `/public/incident/{id}` and `/reports/similar`, as signed links
(it held stored keys before). `POST /incidents/{id}/reporter-notes` takes
`"public": true` to show a note on the public page too; reporters see notes either
way. Migration `0022_public_photos`.

## 24. Kathmandu Valley boundaries and where a report belongs (changed)

**Loaded data.** The valley's boundaries come from OpenStreetMap through Overpass, under
ODbL (© OpenStreetMap contributors; see `data/boundaries/README.md` on the
`data/boundaries` branch). Load both files in one run, so municipalities named only in
Nepali take their English names and codes from their wards:

```
python scripts/import_boundaries.py data/boundaries/kathmandu_valley_municipalities.geojson \
    data/boundaries/kathmandu_valley_wards.geojson
```

With `service_area.json` (section 26) that loads 18 municipalities and 227 wards; without
it, the files hold 30 and 303. KMC, LMC and BMC keep their codes; the others get codes from
their English names (`KIRTIPUR`, `MADHYAPUR-THIMI`, ...). The loader now
reads this GeoJSON shape (`admin_level`, `parent_municipality`, `name:ne`, `osm_id`),
drops invisible characters from names, and places a ward in a municipality loaded in an
earlier run.

**Nepali names.** `GET /municipalities` and the admin municipality and ward lists add
`name_ne`. OSM has no Nepali ward names, so a ward gets
`"<municipality name_ne> वडा नं. <n>"` with Devanagari digits, e.g.
`"काठमाडौँ महानगरपालिका वडा नं. ५"`. Migration `0023_place_names_ne`.

**Where a report belongs.** Once boundaries are loaded, `POST /observations` puts the
report in the municipality it is in, not the reporter's home municipality, and the
answer adds `"placement": {"status", "municipality_code", "ward"}`:

- `IN_WARD`: inside a loaded ward.
- `WARD_UNKNOWN`: inside a municipality but in none of its loaded wards. Kathmandu wards
  24 and 25 are missing (their OSM outlines don't close), so points there land here. The
  municipality takes the report and its municipal office is suggested, as before; the
  server logs "ward unknown" and the observation's provenance has `"ward": "unknown"`.
- A report outside the service area is refused with `422` and
  `{"code": "OUTSIDE_SERVICE_AREA", "message", "message_ne"}`. The service area is the
  valley box the boundaries were fetched for (`SERVICE_AREA_BBOX`, default
  `[85.18, 27.57, 85.56, 27.83]`) and inside one of the loaded municipalities, which
  are the 18 of the three valley districts (section 26).
- With no boundaries loaded nothing changes: the report goes to the reporter's
  municipality and `status` is `NO_BOUNDARIES`.

**Migrations on a fresh database.** `0022` and `0023` now add their columns with
`IF NOT EXISTS`: on a new database `0004` builds those tables from the current models,
and `0022` failed there before.

## 25. Staff limited to wards (new)

An administrator can limit a staff account to some wards of its municipality:
`POST /admin/staff` and `PATCH /admin/staff/{id}` take `"ward_codes": ["1", "4"]`
(`[]` clears it; codes must be wards of the account's municipality, else `422` with
`{"message", "wards": [unknown codes]}`). The staff view adds
`"wards": [{"code", "name", "name_ne"}]`, and the staff sign-in and session answer add
`official.ward_codes`. Moving an account to another municipality clears its wards;
administrators can't be limited. A change applies on the next request, with no new
sign-in. Every change is in the audit log.

An account with no wards works as before, across its municipality. One with wards:

- `GET /staff/queue`, `/staff/dashboard`, `GET /incidents`, `/incidents/{id}` and
  `/map/incidents` hold only incidents in its wards (`/incidents/{id}` answers 404 for
  others).
- Opening or acting on another incident (inspector, assignment, start, resolve, reject,
  notes, photos, area alert from an incident, and every other route that loads one
  incident) answers `403` "This is outside the wards your account covers".
- `?ward=` on the queue, analytics and live events must be one of its wards (`403`
  otherwise). Analytics and `/staff/events` keep to its wards without `?ward=`.
- Area alerts: a `WARD` area must be one of its wards, and a circle or drawn area must
  have its centre in one of them. It can only edit, send or end alerts centred there.
- An incident in no ward (Kathmandu wards 24 and 25) is left to municipality-wide staff.
- Road updates, heatmaps and observations stay municipality-wide: roads cross wards.

An incident's ward is now the ward saved on it or, as the pipeline doesn't save one, the
ward its point lies in. That also fixes `ward` in the queue and inspector and `by_ward`
in analytics, which were always empty or "unplaced". Migration `0024_staff_wards`.

## 26. The service area is the 18 municipalities of the three valley districts (changed)

The importer now applies two files from `data/boundaries/` (see its README):

- `service_area.json` lists the 18 municipalities of Kathmandu, Lalitpur and Bhaktapur
  districts by OSM relation id. Only they and their wards are loaded, and any other
  municipality boundary is unloaded. The 12 edge municipalities from the box (Banepa,
  Belkotgadhi, Dhulikhel, Dhunibesi, Indrasarowar, Kakani, Mandandeupur, Melamchi,
  Panchkhal, Panauti, Shivapuri, Thaha) are gone.
- `corrections.json` fixes names by OSM relation id; wards follow their municipality's
  corrected Nepali name. It fixes Dhulikhel's Nepali name (OSM has Dudhauli's).

What the apps see:

- `POST /observations` outside the 18 answers `422 OUTSIDE_SERVICE_AREA` with the same
  English and Nepali message as before (section 24).
- `GET /municipalities` lists only municipalities with a loaded boundary once any is
  loaded, so a sign-up form offers the 18. Before any boundary is loaded it lists all.
- `/overview` areas: each municipality and ward adds `name_ne`; the last entry for
  incidents outside every boundary now says "Outside the service area".

| District | Municipalities (wards loaded) |
| --- | --- |
| Kathmandu | KMC (30 of 32: 24 and 25 missing), Budhanilkantha 13, Chandragiri 15, Dakshinkali 9, Gokarneshwar 9, Kageshwori Manohara 9, Kirtipur 10, Nagarjun 10, Shankharapur 9, Tarakeshwar 11, Tokha 11 |
| Lalitpur | LMC 29, Godawari 14, Mahalaxmi 10 |
| Bhaktapur | Bhaktapur 10, Changunarayan 9, Madhyapur Thimi 9, Suryabinayak 10 |

## 27. Security review fixes (changed)

- **Ward-limited staff:** `/duplicates` lists only pairs inside the account's wards, and
  merge, keep separate, undo and split answer `403` for an incident outside them.
  `GET /observations` and `/observations/{id}` keep to the wards too (404 outside).
- **`DELETE /me`:** wrong passwords count toward the sign-in lockout. After 5, it answers
  `429 {"code": "TOO_MANY_ATTEMPTS"}` for 15 minutes, even with the right password.
- **`/staff/events`:** at most 3 open streams per account, then
  `429 {"code": "TOO_MANY_STREAMS"}`. A stream checks its sign-in every minute, and if the
  sign-in has ended or the account's role, municipality or wards changed, it sends
  `event: ended` (`{"reason": "SIGN_IN_CHANGED"}`) and closes. The dashboard should sign
  in again, not reconnect with the old token.
- **CSV exports** (analytics, audit): a text cell that starts with `=`, `+`, `-` or `@`
  now starts with an apostrophe.
- **Sign-up and `PATCH /me`:** once boundaries are loaded, a municipality outside the
  service area answers like an unknown code (422).

## 28. Review follow-ups: ward access, place lookups, road map copy (changed)

- **Ward access is stored** (`users.ward_limited`, migration `0025_ward_access`). An
  account limited to wards stays limited when its wards are deleted: it can still sign
  in, but every staff action answers
  `403 {"code": "NO_WARDS", "message": "Your account is limited to wards and has none now. Ask an administrator to set your wards."}`.
- **`/auth/official/me`** adds `ward_access` (`WARDS` or `MUNICIPALITY`) and
  `needs_wards` (limited with no wards left).
- **Admin `GET /admin/staff`, `POST /admin/staff`, `PATCH /admin/staff/{id}`:** each
  account adds `ward_access`, `needs_wards` and `ward_access_review` (the migration's
  reason when it couldn't classify the account: `WARDS_REMOVED`, `ROLE_IGNORES_WARDS` or
  `WARDS_IN_OTHER_MUNICIPALITY`; `null` once an admin edits it). The request bodies take
  `ward_access`:
  - Giving `ward_codes` makes the account `WARDS`.
  - `"ward_codes": []` removes the wards but keeps a `WARDS` account limited (it then
    needs wards). Moving it to another municipality does the same.
  - Only `"ward_access": "MUNICIPALITY"` makes it municipality-wide (422 together with
    ward codes). That is logged as `admin.staff.make_municipality_wide`, with `reason`.
  - Creating an account with no wards makes it municipality-wide, as before;
    `"ward_access": "WARDS"` with no codes makes one that waits for its wards.
- **`POST /places/describe`:** at most 100 points a call (422 past it). Points are
  counted per signed-in account (2,000 in 10 minutes) or, signed out, per network
  address (4,000). Past it: `429 {"code": "RATE_LIMITED"}` with `Retry-After`. If the
  counter can't be reached: `503 {"code": "PLACES_UNAVAILABLE"}`. The staff list's full
  page of 100 is one call.
- **Road map copy:** refreshed when any code that loads or builds the graph, or any
  routing setting it reads, changes. A folder that can't be written logs a warning and
  the API carries on without the copy. A copy other users could write is ignored.

## 29. How, when and where a report photo was taken (new)

The app can say, per photo, how it was taken, when and where. These details are
**recorded by the app, not proof**: a phone's clock and location can be wrong or
deliberately changed. The server keeps them, adds the time it received the photo, and
runs two checks that only point staff at photos worth a second look. A report is
never refused because of them.

**Sending (`POST /observations`)**, two new optional fields:

```json
{
  "media_asset_ids": ["8f0c…", "2d1e…"],
  "sent_later": false,
  "media_capture": [
    {
      "media_asset_id": "8f0c…",
      "source": "in_app",
      "captured_at": "2026-12-26T11:42:10+05:45",
      "latitude": 27.70112,
      "longitude": 85.30018,
      "accuracy_m": 8,
      "heading": 270
    }
  ]
}
```

- `media_capture`: at most 8 entries, at most one per photo, each naming a photo in
  `media_asset_ids`. A photo with no entry, and every photo from an older app that
  sends neither field, counts as `"source": "upload"` with nothing recorded.
- `source`: `"in_app"` (taken with the app's camera) or `"upload"` (picked from the
  phone). Defaults to `"upload"`.
- `captured_at`: ISO 8601 with a UTC offset (`Z` or `+05:45`). Optional.
- `latitude` and `longitude`: optional, but both or neither.
- `accuracy_m`: the phone's estimate in metres, only with a position.
- `heading`: degrees clockwise from north, in [0, 360). Optional.
- `sent_later`: `true` when the app kept the report offline and sent it later.

Refused with `422`, and nothing saved, for values that can't be true: an unknown
`source`; a time without an offset; latitude outside -90..90 or longitude outside
-180..180; only one of the two; exactly 0, 0 (the phone had no fix); `accuracy_m` of 0
or less, over 100,000, or without a position; `heading` outside [0, 360); a number
that isn't a number (NaN); an unknown key; an entry for a photo that isn't in
`media_asset_ids`, or two entries for one photo. A clock that is merely wrong (a day
off, or in the future) is kept, and the time check says so.

**The checks**, worked out when the report is saved:

- `time_check`: `"ok"` when the photo was taken within 10 minutes of when the server
  received it (either way); `"sent_later"` when `sent_later` is true and the photo is
  older than that (never newer); `"mismatch"` otherwise; `"unknown"` when no time was
  recorded. `time_ok` is `true` for `ok` and `sent_later`, `false` for `mismatch`, and
  `null` for `unknown`.
- `distance_m`: metres between where the photo was taken and the report's pin, or
  `null` with no position. `far_from_pin` is `true` when that is more than 100 m plus
  `accuracy_m` (100 m when no accuracy was sent).
- `road_name` and `ward`: the named road at the photo's position (or the nearest named
  road within reach) and the ward it falls in, from the imported map and boundaries;
  `null` when unknown.

**What each reader sees**, as `capture` on each photo:

```json
{
  "basis": "RECORDED_BY_APP",
  "source": "in_app",
  "captured_at": "2026-12-26T05:57:10+00:00",
  "received_at": "2026-12-26T05:58:02+00:00",
  "position": {"latitude": 27.70112, "longitude": 85.30018, "accuracy_m": 8.0},
  "heading": 270.0,
  "road_name": "Bagmati Road",
  "ward": {"code": "7", "name": "Ward 7", "name_ne": "वडा ७"},
  "checks": {"time_ok": true, "time_check": "ok", "distance_m": 14.2, "far_from_pin": false}
}
```

- `basis` is always `"RECORDED_BY_APP"`: show it as "Recorded by the app", never as
  verified. `position` is `null` when none was sent; `ward` is `null` when unknown.
  Times are in UTC.
- **Staff**, `GET /incidents/{id}/inspector`: each entry of `reports[].photos` gains
  `position` (its order in the report) and `capture`. Every staff role that can open the
  inspector gets it, as it already gets each report's pin.
- **The citizen who sent it**, `GET /observations/mine`: each report gains
  `photos: [{"media_asset_id", "position", "capture"}]` for their own photos only.
- **The public**, `GET /public/incidents/{id}`: each entry of `photos` gains only
  `"taken_on": "2026-12-26"` (the day it was taken, in Nepal time, or `null`) and
  `"road_name"` (or `null`). Never a position, heading, time of day, ward or check.
- `GET /me/export` lists each report's `photos` with the same `capture`.

**Deleting an account** treats these details like the photo they belong to: they are
stored on the photo's link to the report, so they are deleted with a deleted photo and
kept with a photo kept as evidence for a live incident.

Migration `0026_photo_capture` (after `0025_ward_access`) adds nullable columns, or
columns with a constant default, to `observation_media`, so no table is rewritten.
Existing photos read as `"upload"` with nothing recorded and `time_check` `"unknown"`,
and their `received_at` is filled from their report's.

## 30. Ended official alerts, the nearest ward, and wards saved on incidents (changed)

### Official area alerts that end, are cancelled or run out

Each person's copy of an official area alert (`kind: "OFFICIAL"` in `GET /alerts`,
`POST /alerts/{id}/read` and the live stream) gains `area_alert`, the alert's state
now. Other alerts have `"area_alert": null`.

```json
{
  "id": "5b0e…",
  "kind": "OFFICIAL",
  "title": {"en": "Water main burst", "ne": "खानेपानी पाइप फुट्यो"},
  "data": {"area_alert_id": "9c1d…", "version": 2, "expires_at": "…", "end_push": "SENT"},
  "area_alert": {
    "id": "9c1d…",
    "status": "ENDED",
    "label": {"en": "Ended", "ne": "समाप्त"},
    "in_force": false,
    "version": 2,
    "sent_at": "2026-12-26T04:10:00+00:00",
    "expires_at": "2026-12-26T10:10:00+00:00",
    "ended_at": "2026-12-26T06:02:11+00:00",
    "ends_at": "2026-12-26T06:02:11+00:00"
  }
}
```

- `status`: `ACTIVE` (in force), `ENDED` (ended by staff), `EXPIRED` (ran out at
  `expires_at`) or `CANCELLED`. `label` is what to show: "Active" / "सक्रिय", "Ended" /
  "समाप्त" for both `ENDED` and `EXPIRED`, "Cancelled" / "रद्द".
- `in_force` is true only for `ACTIVE`. Show an alert as in force only while it is.
- `ended_at`: when staff ended it, or `expires_at` once it ran out; `null` while active.
  `ends_at` is `ended_at` when set, else `expires_at` (when it will end).
- `version` is the alert's current version. A copy whose `data.version` is lower was
  sent before an edit; when staff sent the edit again the person has a newer copy too.
- `data.end_push`: the status of the "Ended" push for this copy, when one was sent.

`GET /alerts` takes `state`: `all` (default, as before), `active` (leaves out official
alerts that are no longer in force, and older copies of one sent again) or `ended`
(only official alerts that are over). Use `state=active` for the list of alerts in
force and `state=ended` (or `all`) for history. `GET /alerts/official` (public) and the
CAP feed already list only alerts in force.

**Live update.** `GET /alerts/events` sends a new event, `alert_update`, whose data is
the whole alert again with the same `id`, whenever a copy changes: staff end or cancel
the alert, or it runs out (the alert job notices within `ALERTS_POLL_SECONDS`, and
announces each alert once). Replace the alert with that `id`; don't count it as new.

```
event: alert_update
id: 5b0e…
data: {"id": "5b0e…", "kind": "OFFICIAL", …, "area_alert": {"status": "ENDED", …}}
```

**Push.** When staff end an alert, each person whose phone showed it (push status
`SENT`, or `LOGGED` without a push provider) and who may get a push now (push on, not
in quiet hours unless official alerts pass them) gets one push for their newest copy:

- title: `Ended: <headline>` / `समाप्त: <headline>`
- body: "This official alert is no longer in force." / "यो आधिकारिक सूचना अब लागू छैन।"
- data: `{"alert_id": "<copy id>", "kind": "OFFICIAL", "area_alert_id", "status":
  "ENDED", "replaces_alert_id": "<copy id>"}`. On a tap, open that alert, and where the
  phone still shows the first notification for `replaces_alert_id`, dismiss it.

An alert that runs out gets no push (its end time was in the first one), and a
cancelled scheduled alert reached no one, so it sends nothing.

### The nearest ward for a point in a ward gap

Ward outlines leave small gaps: about 0.33 km² of Kathmandu is inside the city but in no
ward outline, for example 27.7045, 85.3075 (Basantapur), most of it where wards 24 and 25
are missing in OpenStreetMap. A point inside a municipality but in none of its ward
outlines now takes that municipality's nearest ward if it is within 300 m, never a ward
of another municipality. Farther than that it stays "ward unknown". On the real
boundaries every gap point in Kathmandu is within 300 m of a ward; Basantapur goes to
ward 19, 93 m away. The boundary files are unchanged.

- `POST /observations`: `placement.status` can be `NEAREST_WARD`, with `ward` set to
  that ward's code. The report's provenance records `"ward": "nearest"`.
- `POST /places/describe`: each `ward` gains `"assigned": "IN_WARD"` or `"NEAREST"`.

### The ward saved on each incident

Every incident now saves its ward (the rule above: inside a ward of its municipality,
else the nearest within 300 m), set by the database whenever an incident is created or
its location or municipality changes, whichever code does it. Staff queues, filters,
the incident list and map, the live staff feed, analytics and the public ward
scoreboard all match by that saved ward, so staff limited to wards now see the
incidents in the gaps next to their wards, and raw reports there too.

- Existing incidents were filled in by migration `0027_incident_wards`.
  `scripts/import_boundaries.py` saves them again after every import, and
  `scripts/refresh_incident_wards.py` does it by hand. Both change only incidents
  whose ward would change, so running them again changes nothing.
- The staff queue's and incident views' `ward` gains `"assigned": "IN_WARD"` or
  `"NEAREST"` (an incident in a ward gap, given the nearest ward within 300 m).

## 31. Suggested severity and priority, by rules (new)

Real citizen reports never got a severity or priority, because nothing supplied the
inputs. Each open incident now gets a **suggested severity** and **suggested priority**
from simple, visible rules. They are **suggested by rules, not AI**. The rules and every
weight live in one place, `app/triage/rules.py`, with the reasoning in its opening
comment.

What it is for: **it only sorts the staff queue.** It never closes a road, sends an
alert, or changes trust, routing, service targets, alert drafts, public pages or
anything else. Those still read `severity_score` and `priority_score`, the values staff
set, and the rules never write them. The suggestion lives in its own fields.

**Inputs:** the category; separate people reporting (signed-in accounts, "me too"
included; reports without an account are listed but not counted as separate people);
the photo check (pothole count and size, where a crack counts little); the class of
the nearest mapped road within 30 m; a hospital or clinic, or a school, college or
university, within 300 m; recent rain and a flood-prone road for waterlogging and
floods; and how long it has been open. An input that isn't known adds nothing and is
listed in `missing`, never guessed. With only one report and none of the evidence the
category needs (a checked photo for road damage, a rain reading for waterlogging, or a
second person), it stays **Not scored yet**.

**When:** the `civix.suggest_priority` job (every `PRIORITY_SUGGEST_POLL_SECONDS`,
default 60) scores each open incident that is new, gained a report, changed category
or place, has a newer photo check, or was last scored over 6 hours ago (age counts).
The photo AI job runs it straight after each batch of photos.

**Staff value wins.** `PUT /incidents/{id}/priority` sets or clears staff's own values
(0 to 1):

```json
{"severity": 0.8, "priority": 0.95, "reason": "On the ambulance route"}
```

- Leave a field out to keep it, or send `null` to clear it so the queue goes back to
  the suggestion. Severity needs the change-severity permission (reviewer and up);
  priority needs that or the assign permission (operator). Out of range: `422`.
  It is recorded in the incident's history and the audit log.
- Staff severity is the same value a review's severity correction sets, so service
  targets and alert drafts read it as before.
- Answer: `{"id": "...", "triage": {...}}`, as below.

**What staff see.** Each item of `GET /staff/queue` and the `incident` of
`GET /incidents/{id}/inspector` gain `triage`:

```json
"triage": {
  "severity": {"value": 0.65, "source": "SUGGESTED_BY_RULES", "band": "medium"},
  "priority": {"value": 0.95, "source": "STAFF"},
  "suggestion": {
    "status": "SCORED",
    "label": "Suggested by rules",
    "basis": "SUGGESTED_BY_RULES",
    "rules_version": "triage-rules-1",
    "why_not": null,
    "severity": {
      "value": 0.65, "points": 65, "band": "medium",
      "reasons": [
        {"points": 30, "text": "Pothole reported"},
        {"points": 20, "text": "Photo check found 2 potholes"},
        {"points": 15, "text": "A large pothole fills much of the photo"}
      ]
    },
    "priority": {
      "value": 0.58, "points": 58,
      "reasons": [
        {"points": 33, "text": "Half of the suggested severity (65)"},
        {"points": 0, "text": "1 separate person reported it"},
        {"points": 15, "text": "On a primary road"},
        {"points": 10, "text": "Bir Hospital is within 300 m"},
        {"points": 0, "text": "Reported today"}
      ]
    },
    "missing": [],
    "computed_at": "2026-12-26T12:40:00+00:00",
    "scored_with": {"reports": 1, "category": "POTHOLE"}
  }
}
```

- `severity` and `priority`: what the queue uses. `source` is `STAFF` (staff set it;
  the rules never change it), `SUGGESTED_BY_RULES`, or `NOT_SCORED` (`value` is
  `null`). `band` is low (under 0.4), medium (0.4 to 0.69) or high (0.7 and up).
- `suggestion`: the rules' own answer, shown for "Why this priority?" even when staff
  set a value. `status` is `SCORED` or `NOT_SCORED`. When `NOT_SCORED`, `label` is "Not
  scored yet", `severity` and `priority` are `null`, `why_not` says why in plain words,
  and `missing` lists what would let it be scored. Each reason is one line, with the
  points it added (0 when the input was known but added nothing). Show "Suggested by
  rules", never "AI".
- `missing`: plain names of what wasn't known, such as "Photo check (a photo is waiting
  to be checked)", "Road class (the road map is not loaded)", "Nearby hospitals and
  schools (the facility map is not loaded)", or "Recent rain (the rain feed is not
  available)".
- The top-level `severity` and `priority` of a queue item stay the staff values, as
  before (often `null`).
- `GET /staff/queue?sort=priority` (and `sort=severity`) orders by staff value first,
  then the suggestion, and puts "Not scored yet" last.

Migration `0028_suggested_priority` adds nullable columns to `incidents`
(`suggested_severity`, `suggested_priority`, `suggestion`, `suggestion_at`), so no
table is rewritten. The job fills them in.

## Server settings the apps may notice

`REPORTS_PER_ACCOUNT`, `REPORTS_PER_ADDRESS`, `REPORT_RATE_WINDOW_SECONDS`,
`PLACES_DESCRIBE_POINTS_PER_ACCOUNT`, `PLACES_DESCRIBE_POINTS_PER_ADDRESS`,
`PLACES_DESCRIBE_WINDOW_SECONDS`, `ROUTING_NETWORK_CACHE_DIR`,
`TRUSTED_PROXY_HOPS` (how many proxies may set `X-Forwarded-For`),
`REPORT_HASH_SECRET`, `TRIP_STORE`, `RATE_LIMIT_STORE`, `ROAD_RISK_TABLE_FILE`,
`DEFAULT_MUNICIPALITY_CODE`, `SERVICE_AREA_BBOX`, `AFTER_PHOTO_URL_SECONDS`, `DUPLICATE_MATCHER`,
`DUPLICATE_TEXT_MODEL`, `DUPLICATE_TEXT_THRESHOLD`, `REPLAY_RAIN_DIR`, and for live rain
`RAIN_SOURCE_URL`, `RAIN_GRID_CELL_DEG`, `RAIN_INGEST_MINUTES`,
`RAIN_FEED_MAX_AGE_MINUTES`, for the overview `RAIN_FORECAST_URL`,
`RAIN_FORECAST_CACHE_MINUTES`, `RAIN_FORECAST_TIMEOUT_SECONDS`, `OVERVIEW_CACHE_SECONDS`,
`OVERVIEW_HEATMAP_CELL_M`, and for photo AI `CIVIX_DAMAGE_MODEL`,
`PHOTO_AI_MIN_CONFIDENCE`, `PHOTO_AI_POLL_SECONDS`, `PHOTO_AI_BATCH`, for suggested
priority `PRIORITY_SUGGEST_POLL_SECONDS`, and for alerts
`ALERTS_POLL_SECONDS`, `ALERT_STREAM_STORE`, `ALERTS_PUSH_PROVIDER`, `CIVIX_PUSH`,
`EXPO_PUSH_URL`, `EXPO_ACCESS_TOKEN`, `EXPO_TIMEOUT_SECONDS`, `CAP_SENDER`,
`CAP_SENDER_NAME`. The Celery worker now runs
`celery -A app.celery_entry.celery_app worker --beat`, which adds the rain, photo AI
and alert jobs to the existing outbox job.
`IDENTITY_PROXY_SHARED_SECRET` is no longer read. `CIVIX_ENV=production` makes the API refuse to start with development defaults (see `docs/deploy.md`), and an unexpected error now answers `500 {"detail": {"code": "INTERNAL_ERROR", ...}}` without details.
