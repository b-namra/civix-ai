# Product gaps: backend against the feature-complete spec

Audit of `integration/trust-stack` at `4572917` (2026-12-23). It compares what the
backend serves with the citizen app and official dashboard spec. No code was changed for this audit.
All paths start with `/api/v1`. "Endpoints" are what exists today; "Needed" is
what a feature-complete app still needs from the backend.

**DONE**: the backend serves it. **PARTIAL**: some of it exists, the rest is listed.
**MISSING**: nothing serves it yet.

## Summary

| Area | DONE | PARTIAL | MISSING |
| --- | --- | --- | --- |
| Citizen (20 rows) | 10 | 5 | 5 |
| Officials (17 rows) | 4 | 10 | 3 |

The biggest gaps:
- **Accounts:** account and data deletion, and staff and role management over the API (staff are made by a command-line tool).
- **Settings:** saved places, notification settings and quiet hours.
- **Reporting:** "me too" on an existing incident, and a pre-submit duplicate check.
- **Staff work:** a reject that closes the incident with a reason, SLA, analytics with CSV, area alerts with a reach count, and a manual road override that can clear a reported verdict.
- **Boundaries:** there's no loader for municipality or ward boundaries, so ward scoping, ward analytics and area counts have nothing to place things by.

## Citizen app

| # | Item | Status | Endpoints today | Needed |
| --- | --- | --- | --- | --- |
| C1 | Onboarding | PARTIAL | `POST /auth/register`, `POST /auth/login`, `GET /auth/me` | A profile with language (EN/NE) and home municipality that the citizen can change (`PATCH /auth/me`). Today the language is only stored per push device, and the municipality is set once at sign-up. |
| C2 | Guest read-only | DONE | Public without sign-in: `/overview`, `/public/*`, `/places/*`, `/routes/plan`, `/routes/compare`, `/routing/stretches/{id}/assessment`, `/road-updates/public`, `/alerts/cap.xml` | Nothing for reading. Reporting, alerts and "my reports" correctly need sign-in. A short "what guests can do" list would help the app's sign-in prompt. |
| C3 | Overview | DONE | `GET /overview` (heatmap, roads, warnings, areas, freshness) | Area counts need loaded boundaries (see O13). |
| C4 | Place search | DONE | `GET /places/search`, `GET /places/nearest`, `GET /places/status` | Nothing. |
| C5 | Routing with vehicle and departure time | DONE | `POST /routes/plan` and `/routes/compare` (`vehicle` CAR/MOTORCYCLE/FOOT, `depart_at`, `mode`) | Nothing. Each road is judged at the time the trip reaches it, so a scheduled closure counts from its start. |
| C6 | Reroute | DONE | `POST /routes/reroute`, live trips: `POST /routes/{trip_id}/accept`, `/position`, `/keep`, `GET /routes/{trip_id}/live`, `/events` | Nothing. |
| C7 | Road status with reasons | DONE | `GET /routing/stretches/{id}/assessment` (status, confidence, reasons, flood-prone), `GET /map/roads`, `/overview` roads layer | Nothing. |
| C8 | Reporting with nearby-duplicate check | PARTIAL | `POST /observations` (merging runs after submit, and the result shows later in "my reports"). `GET /public/nearby` lists public incidents near a point. | A pre-submit check, for example `GET /observations/similar?lat&lon&category`: open incidents of the same report category within the merge radius, with distance and photo thumbnail. It would use the same rules as `fusion.py`, so "this looks like X" matches what the server would merge. |
| C9 | "Me too" on an existing incident | MISSING | None | `POST /incidents/{id}/me-too` (signed in, rate-limited). It would add an observation linked to the incident, raise `observation_count`, count once per person, and be optionally offline-idempotent with a client id. It would show in "my reports". |
| C10 | Offline-safe idempotent submission | DONE | `POST /observations` with `source_id`: a repeat answers `duplicate: true` with the first observation. Uploads: `POST /media/uploads` and `/complete`, with size and type limits. | The same for "me too" (C9). It would also help to document a retry policy for the upload step (a presigned URL can expire while offline). |
| C11 | AI result on the report | DONE | `photo_ai` in the `POST /observations` answer and in `GET /observations/mine` (status, classes with report category, model version, or the reason it wasn't assessed) | Nothing (contract 2.0 since #28). |
| C12 | My reports timeline | PARTIAL | `GET /observations/mine`: status, incident, road status, resolution, photo AI | A per-report timeline of public steps (received, verified, assigned to an office, work started, resolved, reopened) with times, for example `GET /observations/mine/{id}/timeline`. Today only the current status and the resolution show. |
| C13 | Office notes | PARTIAL | The resolution note shows in "my reports" (`incident.resolution.note`). `GET /incidents/{id}/responsible-office` is staff-only. | A citizen-visible note on each public step: which office has it, the expected date, and the work note. It needs a staff flag "visible to reporter" on notes, because staff notes are internal today. |
| C14 | After-photo | DONE | `GET /incidents/{id}/after-photo` (signed, time-limited), and `after_photo_url` in "my reports" | Nothing. |
| C15 | Confirm or reopen | DONE | `POST /incidents/{id}/reporter-response` (fixed / not fixed within 7 days; "not fixed" reopens) | Nothing. |
| C16 | Alerts for areas and trips, push, quiet hours | PARTIAL | `/alerts/subscriptions` (AREA, TRIP, PLANNED), `/alerts`, `/alerts/events` (live stream), `/alerts/read-all`, `/alerts/devices` (Expo push) | Quiet hours (start, end, time zone) per person, with urgent official alerts allowed through. The engine has a per-news quiet period and an hourly cap, but no do-not-disturb window. |
| C17 | Saved places | MISSING | None | `GET/POST/PATCH/DELETE /me/places` (name, kind such as home or work, point, optional address), used by routing and by area alerts. |
| C18 | Notification settings | MISSING | Only per-subscription create and delete, and a language per push device | `GET/PUT /me/notification-settings`: push on/off, which kinds (road changes, rain, official alerts, report updates), quiet hours (C16), language. The alert engine and push would read it. |
| C19 | Delete my account and data | MISSING | None | `DELETE /auth/me` (re-auth required). It would delete or anonymise the user's observations (keep the incident counts, drop the reporter link, description and photos unless an official already published them), subscriptions, devices, sessions, live trips and road reports' reporter link. It needs an audit record without personal data. `road_evidence_items` is append-only, so reporter ids there need an anonymising exception. Plus `GET /auth/me/export` for a copy of the data. |
| C20 | Help and about content | MISSING | None | Static content can live in the apps. If it should be editable without a release: `GET /content/{slug}?lang=en\|ne` (help, about, privacy, data sources and attributions: OSM, Open-Meteo, the risk table). |

## Official dashboard

| # | Item | Status | Endpoints today | Needed |
| --- | --- | --- | --- | --- |
| O1 | Roles scoped to ward or municipality, admin | PARTIAL | Roles VIEWER, REVIEWER, OPERATOR, SUPERVISOR, SYSTEM_ADMIN, with permissions in `app/security/rbac.py`. Municipality scope is checked on incidents and road updates. | Ward scope: a `ward_id` (or a list) on staff accounts, applied to the queue, inspector, analytics and alerts. Wards need boundaries first (O13). |
| O2 | Command centre data including SLA | PARTIAL | `/overview`, `/map/incidents`, `/map/heatmaps`, `/map/roads`, `GET /incidents` | SLA: targets per category and severity (configurable), with due and overdue state per incident. Assignment already takes `due_at`, so overdue can be computed from it. A summary endpoint, for example `GET /official/dashboard`: open by status, overdue, due today, new in 24 h, mean time to verify and resolve. |
| O3 | Queue | PARTIAL | `GET /incidents` (filter by status and category, paging) | Sort by priority, age or SLA; filters for report category, ward, office, assigned team, overdue and "needs review"; total count. |
| O4 | Inspector with AI category and severity | PARTIAL | `GET /incidents/{id}` (category, severity, impact, priority, events), `/context`, `/complaint`, `/responsible-office` | Add the AI side: the photo AI's predicted report category and confidence, per-photo detections, the report category, visual severity, the linked observations with their photos (signed links), and the duplicate candidates. |
| O5 | Merge or split | DONE | `GET /duplicates`, `POST /duplicates/{id}/merge`, `/keep-separate`, `/duplicates/merges/{id}/undo`, `/duplicates/observations/{id}/split` | Nothing. |
| O6 | Assign, start, resolve | DONE | `POST /incidents/{id}/assignment` (team, due date, notes, priority), `/start-work`, `/resolution` (after-photo and note required), `/reopen` | Nothing. |
| O7 | Reject with reason | PARTIAL | `POST /incidents/{id}/review` with `decision: REJECTED` records the review, but the incident keeps its status and the note is optional. `/visibility` can hide it. | A reject that requires a reason code and note, moves the incident to DISMISSED, hides it from the public map, and tells the reporters with the reason. |
| O8 | History | DONE | `GET /incidents/{id}/actions` (every step with actor, explanation and metadata, supervisor or audit permission) | Nothing for incidents. Staff-wide audit is O17. |
| O9 | Official closures: post, schedule, edit, end | DONE | `GET/POST /official/road-updates`, `/select`, `PATCH /{id}`, `/{id}/end`, `/{id}/extend`, `/{id}/history`, public `GET /road-updates/public` | Nothing. |
| O10 | Manual override of road status with reason and expiry | PARTIAL | An official update (CLOSED, VEHICLE_RESTRICTION, ONE_WAY, SLOW) with a note and an expected end overrides reported verdicts while active. | An "OPEN, checked by staff" override that clears a reported LIKELY_BLOCKED or CAUTION verdict until an expiry, with a required reason. The rules would treat it as official evidence, and routing would drop the reported slowdown. Today staff can only make a road worse, not mark it clear. |
| O11 | Evidence behind a road's status | PARTIAL | `GET /routing/stretches/{id}/assessment` (reasons: official, citizen counts, photo, risk and rain with weights), `GET /routing/evidence` (list) | A staff view of the individual reports behind a verdict: time, condition, account age and weight, which ones counted, linked observations and photos. Reporter identity stays hidden; only keyed hashes are kept. |
| O12 | Compose and send official alerts EN/NE for an area, CAP preview, reach count | PARTIAL | `POST /incidents/{id}/actions/alerts` (draft text, severity, channels, expiry), `POST /alerts/{id}/approval` (publish), CAP feed `GET /alerts/cap.xml` and `/alerts/cap/{identifier}.xml`, public `GET /public/alerts` | An alert not tied to one incident, for a drawn area or a municipality or ward, with text in English and Nepali. A CAP preview before publishing (`POST /official/alerts/preview`). A reach count: how many subscriptions and push devices the area reaches. Delivery to subscribers and push (published alerts don't go through the subscriber alert engine today). |
| O13 | Analytics | PARTIAL | `GET /public/wards/scoreboard` (open issues and fix times per ward), `/overview` areas | `GET /official/analytics`: counts by report category, ward and time bucket (day or week); resolution-time percentiles; SLA met or missed; worst roads (most reports or longest not-OK); trends. Each with `?format=csv` export. Ward figures need ward boundaries loaded. There's no loader for municipality or ward boundaries today (the `wards` and `municipalities.boundary` tables exist but nothing fills them). |
| O14 | Admin: staff and roles | MISSING | Command line only: `python -m app.security.admin` and `scripts/seed_deploy.py --demo-accounts` | `GET/POST/PATCH /admin/staff` (create, change role or scope, deactivate, reset password), SYSTEM_ADMIN or SUPERVISOR within their municipality, every change audited. |
| O15 | Admin: offices and wards | MISSING | Offices come from `municipalities.configuration` (set by the seed). Wards have no loader. | `GET/PUT /admin/municipalities/{code}/offices`. `POST /admin/wards/import` (GeoJSON) and the same for municipality boundaries. A command to load the official ward boundaries. |
| O16 | Admin: routing rules | MISSING | `rules.Params` in code (thresholds, weights, half-lives, merge distances) | Read-only `GET /admin/rules` at least (the values in force, labelled uncalibrated). Editable values need a stored, versioned rule set with audit; that's a bigger change, and the safety caps should stay fixed. |
| O17 | Audit log of staff actions | PARTIAL | `audit_logs` rows are written for reviews, visibility, alerts, assignment, work, resolution, reopen and routing actions. Road updates keep their own `road_update_events`. Per incident: `GET /incidents/{id}/actions`. | `GET /admin/audit` (filter by actor, action, resource, time; paging; CSV) over `audit_logs` and road update events. Sign-ins and staff-admin changes should be audited too. |

## Suggested order

1. **Boundaries:** municipality and ward loader (O13, O15). It unblocks ward scope, ward analytics and area counts.
2. **Citizen essentials:** account deletion and export (C19), profile and notification settings with quiet hours (C1, C16, C18), saved places (C17).
3. **Reporting:** similar-incidents check and "me too" (C8, C9), and the public timeline with reporter-visible notes (C12, C13).
4. **Staff work:** reject with reason (O7), inspector AI fields (O4), queue sorting and filters (O3), SLA and the dashboard summary (O2).
5. **Roads:** the staff "OPEN" override (O10) and the evidence detail (O11).
6. **Area alerts:** EN/NE, CAP preview and reach count, delivered to subscribers (O12).
7. **Analytics with CSV (O13), staff admin (O14), audit list (O17), read-only rules (O16).**
8. **Content endpoint (C20), only if help text must change without an app release.**
