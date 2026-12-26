# Alerts

Citizens follow a **saved area** (a circle up to 3 km), a **live trip** (a route from
`POST /routes/plan`), or a **planned trip** they take at a usual time, and get alerts in
the app, live, and (later) on the phone.

## Planned trips

`POST /alerts/subscriptions` with `kind: "PLANNED"` and a `plan`:

```json
{"kind": "PLANNED", "name": "Office",
 "plan": {"origin": {"lat": 27.7172, "lon": 85.3240},
          "destination": {"lat": 27.6857, "lon": 85.3130},
          "vehicle": "MOTORCYCLE", "mode": "FASTEST",
          "departs_at": "08:15", "days": [0, 1, 2, 3, 4],
          "before_minutes": 60, "after_minutes": 30}}
```

* `departs_at` is local time (`DISPLAY_TIMEZONE`, default Asia/Kathmandu); `days` are
  weekdays, 0 is Monday (empty: every day).
* On save, the **normal route** (no road problems) is planned once. Its stretches,
  rain cells, `normal_duration_seconds` and `normal_distance_m` are stored with the
  subscription. A planned trip does not expire; remove it to stop.
* The **trip window** runs from `before_minutes` before the usual departure to
  `after_minutes` after it. During the window, every alert run checks the route's
  stretches. A stretch counts as blocked when an official closure is in effect on it,
  or its latest rules verdict is CLOSED or LIKELY_BLOCKED and is not older than
  `trip_alert_verdict_max_age` (6 h; verdicts are only written when they change).
  This catches a road that turned bad during the window, and one that turned bad
  overnight, as soon as the window opens.
* The alert says which road, the usual departure time, and how much longer the trip
  takes on the route planned **now** around today's problems (official closures and
  current evidence, as `POST /routes/plan` would), or that no route was found. The
  numbers are in `data`: `normal_duration_seconds`, `reroute_duration_seconds`,
  `delay_seconds`, `reroute_found`, `affected_stretches`, `departs_at`.
* One alert per departure and status: one for LIKELY_BLOCKED, and one more if it
  gets worse to CLOSED. The usual quiet period and hourly limit apply. Rain alerts
  reach a planned trip only during its window.

## What makes an alert

The worker's alert job (`civix.scan_alerts`, every `ALERTS_POLL_SECONDS`, default 30 s)
looks at:

| Source | Alert | Says |
| --- | --- | --- |
| A road's verdict changes to `LIKELY_BLOCKED` (`road_assessments`) | `ROAD_STATUS`, source `CITIZEN_REPORTS` | "Several people report…; not an official closure" |
| A road's verdict changes to `CLOSED`, or an official closure takes effect (`road_updates`) | `ROAD_STATUS`, source `OFFICIAL` | "Officials have closed a road…" |
| Rain over the area or route passes 30 mm in 3 h or 50 mm in 24 h | `RAIN`, source `RAIN_HEURISTIC` | the amount, and that it is a reporting-rate heuristic, not a flood forecast |

Only a change counts: a stretch that stays `LIKELY_BLOCKED` with a new confidence is
not news. Rain alerts only when a window crosses its threshold, and never when the
rain feed is down or stale.

## Not too many

All limits are in `app/roadevidence/rules.py` (`Params`):

* `alert_quiet_period` (2 h): the same news (same road and status, or the same rain
  window of the same subscription) reaches a person once. A road flapping between
  `OPEN` and `LIKELY_BLOCKED` alerts once.
* one alert per person per change, even if two of their subscriptions cover the road;
* `alert_user_hourly_limit` (6): more than this in an hour are still listed in the
  app but marked `RATE_LIMITED`, and are not sent live or to the phone;
* `alert_max_subscriptions` (20) and `alert_area_max_radius_m` (3000).

## Text

`app/alerts/templates.py` holds every sentence, in English and Nepali (Devanagari
digits in Nepali). Nothing is machine-translated. The Nepali was written for this
project and should be checked by a native speaker before release.

## Delivery

* **In-app list:** `GET /alerts`, `POST /alerts/{id}/read`, `POST /alerts/read-all`.
* **Live:** the job publishes each sent alert on Redis (`civix:alerts`), like trip
  changes. `GET /alerts/events` streams the person's alerts; the existing trip
  stream `GET /routes/{trip_id}/events` adds `event: alert` for that trip.
* **Phone push:** `app/alerts/push.py` defines `PushDelivery`. Choose the provider
  with `CIVIX_PUSH` (or the older `ALERTS_PUSH_PROVIDER`): `none` (default, off),
  `log` (writes to the log) or `expo`.
  * **Expo:** the app registers each phone's Expo push token with
    `POST /alerts/devices` (`{"token", "platform", "language": "en" | "ne"}`) and
    removes it on sign-out with `POST /alerts/devices/remove`. Each delivered alert is
    sent to every registered phone of that person, in the phone's language, through
    `EXPO_PUSH_URL` (Expo's service by default; `EXPO_ACCESS_TOKEN` only if the Expo
    project requires it). The alert's `push_status` becomes `SENT`, `NO_DEVICE` or
    `FAILED`. A phone Expo answers `DeviceNotRegistered` for is deleted. A phone
    registered again by another account moves to that account. At most 10 phones per
    person.
  * Tokens are secrets of a kind: they are never written to the log, and answers
    show only the last four characters (`token_hint`).
  * Not done yet: Expo's later delivery receipts are not read, so a phone that stops
    working after Expo accepted a message is removed on the next send instead.

## CAP 1.2 feed (official only)

`GET /alerts/cap.xml` is an Atom feed with one CAP 1.2 message per official alert:
published incident alerts (approved by staff) and official road closures in effect.
Each road closure has an English and a Nepali `info`. Public fields only: no staff
names, no notes. `GET /alerts/cap/{identifier}.xml` returns one message. Set
`CAP_SENDER` and `CAP_SENDER_NAME` for the deployment. The tests validate every
message against the OASIS CAP 1.2 schema (`tests/fixtures/cap/CAP-v1.2.xsd`).

## Known limits

* An area's roads are worked out when it is saved; after a map re-import, save it
  again.
* `GET /alerts/events` needs the `Authorization` header, which browsers' built-in
  `EventSource` can't send; the mobile app's SSE library can.
