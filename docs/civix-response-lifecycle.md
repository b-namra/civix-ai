# Official response to citizen reports

What happens after the pipeline has made an incident, and what officials, reporters and the public can do with it.

## Lifecycle (one state machine, `IncidentStatus`)

`DETECTED/UNVERIFIED → VERIFIED → ACKNOWLEDGED → ASSIGNED → IN_PROGRESS → RESOLVED`, with `RESOLVED → REOPENED` and `DISMISSED` as a dead end.
Every route that changes a status calls `app/services/lifecycle.move`, which refuses any move the machine does not list. A dismissed incident can therefore not be reviewed, assigned or verified, and no step can be skipped.

| Action | Endpoint | From → to |
| --- | --- | --- |
| Review (confirm/correct) | `POST /incidents/{id}/review` | waiting → VERIFIED (later states keep their status) |
| Assign | `POST /incidents/{id}/assignment` | VERIFIED → ACKNOWLEDGED → ASSIGNED; REOPENED → ASSIGNED; ASSIGNED may change team |
| Start work | `POST /incidents/{id}/start-work` | ASSIGNED → IN_PROGRESS |
| Resolve | `POST /incidents/{id}/resolution` | IN_PROGRESS → RESOLVED. Needs `after_photo_media_asset_id` (a new photo, not one from the reports) and a note |
| Reporter answers | `POST /incidents/{id}/reporter-response` | `CONFIRMED` keeps RESOLVED and marks the fix verified; `NOT_FIXED` → REOPENED. Only a reporter of that incident, only within 7 days of `resolved_at`, one answer |
| Official reopen | `POST /incidents/{id}/reopen` | RESOLVED → REOPENED |

Reopening also takes the incident out of "resolved" on the public side.

## Responsible office

`GET/POST /incidents/{id}/responsible-office`. The suggestion comes from `app/application/offices.py` (category, then road class for road problems, then subtype keywords for utilities). It is **labelled a draft** until an official posts a choice, which is saved in `incidents.assigned_authority`, in the incident history and in the audit log. A municipality can override rows in `municipalities.configuration["responsible_offices"]`. The default table is a first guess and has not been checked with any office.

## Complaint text

`GET /incidents/{id}/complaint[?office=KEY]` returns an English and a Nepali letter. They contain the category, ward, coordinates, map link, first-report date (AD), report count, status and reference. They never contain the reporters' words or identity. Nothing is sent by the system.

## Public interfaces

* Open311 GeoReport v2, read only: `/api/v1/open311/v2/services.json`, `requests.json`, `requests/{id}.json`. JSON only. Public incidents only; the description is generated from the category; `agency_responsible` appears only after an official chose the office.
* `GET /api/v1/public/wards/scoreboard[?municipality=code]`: per ward, open public issues, fixed issues and the median days from first report to fixed. Wards come from the `wards` table; an incident is placed by its saved ward or by the ward boundary that contains it.
