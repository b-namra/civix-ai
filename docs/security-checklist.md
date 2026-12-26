# Security checklist (re-run 23 December 2026 on `integration/trust-stack`; first run 19 December)

Each item was checked against the code and, where marked, a focused test. "Partial"
means part of the item holds and the gap is named with its fix.

| # | Item | Result | Evidence |
| --- | --- | --- | --- |
| 1 | Auth and roles | **Pass** | One login (`Authorization: Bearer`), role and municipality from the database only. Staff accounts come only from the admin command (`test_official_boundary.py::test_no_http_route_creates_an_official`, `::test_staff_accounts_come_only_from_the_admin_command`). A citizen token is refused by every official endpoint (`::test_a_citizen_token_is_refused_by_every_official_endpoint`). Staff can't change another municipality's road update (`test_road_updates_api.py::test_official_cannot_change_another_municipalitys_update`). Five wrong passwords lock the account (`::test_wrong_passwords_lock_the_account_and_logout_ends_the_session`). A person's alerts and subscriptions are theirs only (`test_alerts.py::test_alerts_are_private_and_subscriptions_are_checked`). |
| 2 | Rate limits | **Partial** | Road and civic reports: per account and per network address, counted in Redis so every API process shares them (`test_road_evidence_abuse.py`, `test_road_evidence_db.py::test_five_fresh_accounts_on_one_address_through_the_real_api`). Sign-in and sign-up: per address, plus the account lockout. Alerts: 20 subscriptions and 6 sent alerts an hour per person. **Gap:** the sign-in/sign-up address counter lives in the API process's memory (fine for the single API container in `deploy/docker-compose.prod.yml`, not for several), and route planning, replay and public reads have no limit in the app. **Mitigation now:** the reverse proxy limits requests per address (`docs/deploy.md`). **Fix later:** move the sign-in counter to Redis like the report counters. |
| 3 | Upload size and type | **Partial** | `POST /media/uploads` refuses a declared size over `MAX_UPLOAD_BYTES` (25 MB, 413), any type but JPEG, PNG and MP4 (415), and needs a sign-in (`test_upload_limits.py`). **Gap:** the signed upload URL binds the content type but not the size, so a client could upload more than it declared. **Fix:** sign a POST policy with `content-length-range` in `app/services/object_storage.py`, which belongs to the other agent, so it is not changed here. |
| 4 | CORS | **Pass** (production) | With `CIVIX_ENV=production` the API refuses to start if `CORS_ALLOW_ORIGINS` contains `*` (`test_production.py`). Only listed origins get CORS headers (`test_production.py::test_cors_answers_only_the_listed_origins`). Credentials are off. Development keeps `*`. |
| 5 | Secrets only in the environment | **Pass** (production) | `deploy/docker-compose.prod.yml` has no default for any secret: compose stops if one is missing. The API refuses to start in production with a development password, a missing S3 secret, a missing or short `REPORT_HASH_SECRET`, development accounts allowed, or demo roads (`test_production.py`). `.env` and `deploy/.env.prod` are ignored by git. A scan of tracked files found no keys or tokens. The development `docker-compose.yml` still has development defaults, which is intended. |
| 6 | No stack traces in answers | **Pass** | An unexpected error answers `500 {"detail": {"code": "INTERNAL_ERROR", "message": "Something went wrong."}}` and is logged on the server only (`test_production.py::test_an_unexpected_error_answers_without_a_stack_trace`). Uvicorn runs without its server header. |

Also in place: security headers on every answer (`nosniff`, `DENY` framing, no
referrer, `default-src 'none'`), report photos in a private bucket with short signed
links, `TRUSTED_PROXY_HOPS=1` required in production so rate limits see real addresses,
the production image runs as a non-root user with a health check, and no model, image or
dataset is copied into it.

Not checked here: the production image was not built (no Docker daemon on the build
machine), and the TLS setup is the reverse proxy's, described in `docs/deploy.md`.

## Release review, 23 December 2026

Everything added since the first run was reviewed: the admin API, ward limits, the area
alert composer, account deletion and export, saved places and notification settings,
"me too", report timelines and notes, public incidents, road clearances, analytics and
`/staff/events`. Every route was listed with the guards it depends on.

| # | Area | Result | What was found and done |
| --- | --- | --- | --- |
| 7 | Auth and roles on new routes | **Pass** | Admin routes need SYSTEM_ADMIN; area alerts need a composer or approver permission; staff events, the queue, inspector, reject and photo publishing check permissions. The citizen-token test now also probes admin, content admin, area alert and staff event routes (guards are marked `staff_only`), and all answer 403. Before this, the test missed area alerts and failed. |
| 8 | Ward scoping | **Fixed** | Duplicate review (list, merge, keep separate, undo, split) and the observation list and detail ignored an account's wards. Both now keep to them (`test_security_review.py`). The scope check no longer uses `NOT` on a value that can be NULL; that bug let a cross-ward merge through. |
| 9 | Account deletion | **Fixed** | `DELETE /me` needs the password, but wrong passwords weren't counted, so a stolen session could guess it. Wrong passwords now count toward the sign-in lockout (5 tries, then 429 for 15 minutes). |
| 10 | Live streams | **Fixed** | A `/staff/events` stream kept running up to an hour after its sign-in was ended or the account's wards changed, and one account could open any number of streams, each polling the database. Streams now re-check the sign-in every minute and end with `event: ended`, and an account may have 3 open streams per API process (429 `TOO_MANY_STREAMS`). The citizen `/alerts/events` stream reads from an in-memory hub, with no database polling. |
| 11 | CSV exports | **Fixed** | Analytics and audit CSV wrote text as is, so a reason or a name starting with `=` would run as a spreadsheet formula. Such cells now start with an apostrophe. |
| 12 | Boundary import | **Fixed** | A self-crossing outline was stored as is, and would make every point-in-ward check near it fail with an error. Outlines are repaired on import. |
| 13 | Service area | **Fixed** | Sign-up and `PATCH /me` accepted any municipality code, including ones outside the service area. Once boundaries are loaded, only served municipalities are accepted. |
| 14 | Input validation | **Pass** | Request bodies have length and range limits (alert text, content pages, places, notes, quiet hours, time zone). Polygons are limited to 200 points and 25 km², public incident boxes to 2 km, analytics to 366 days, and saved places to 20 per person. |
| 15 | Privacy | **Pass** | The public incident pages never show reporters, private notes or unapproved photos (`test_public_drilldown.py`). Account deletion removes places, settings, devices, subscriptions and sessions, keeps reports without the reporter link, and writes an audit entry without personal data. Exports go only to the account holder. |
| 16 | Rate limits | **Partial** | Sign-in and sign-up limits now use Redis, shared across processes (the gap from the first run is closed). Reports and "me too" are limited per account and address. **Still open:** public reads (`/public/*`, `/reports/similar`, `/content`) and route planning have no limit in the app, so the reverse proxy's per-address limit must stay on (`docs/deploy.md`). The stream cap is counted per process. |

Still open from the first run: the signed upload URL binds the type but not the size
(`app/services/object_storage.py`, the other agent's file).
