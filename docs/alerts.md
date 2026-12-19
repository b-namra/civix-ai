# Alerts

Citizens follow a **saved area** (a circle up to 3 km) or a **planned trip** (a route
from `POST /routes/plan`) and get alerts in the app, live, and (later) on the phone.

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
* **Phone push:** `app/alerts/push.py` defines `PushDelivery`. `ALERTS_PUSH_PROVIDER`
  is `none` (default) or `log` (writes to the log). No Expo, FCM or APNs code exists
  yet; a provider would implement `PushDelivery.send` and be chosen in
  `push_delivery()`.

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
