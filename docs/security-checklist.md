# Security checklist (re-run 19 December 2026, branch `feat/deploy`)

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
