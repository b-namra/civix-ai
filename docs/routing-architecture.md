# Routing architecture

Civix routes on the real Kathmandu Valley street network imported from OpenStreetMap. The road network lives in PostGIS and in the API process; the browser only ever receives the one route it asked for.

## Data model

- **Junction** (`routing_nodes`): an OSM node where two or more roads meet, or where a road ends.
- **Stretch**: the road between two junctions. Its ID is `st-` plus a hash of its node sequence, so it stays the same on every import as long as OSM keeps those nodes. Both travel directions share it as `physical_segment_id`, and every OSM way it came from is kept in `osm_way_ids`. Closing one stretch closes one block, not the whole named road.
- **Directed edge** (`routing_edges`): one travel direction of a stretch, `{stretch}:f` or `{stretch}:b`, with access (`yes`, `no` or `unknown`) and an estimated speed for each vehicle.
- **Import** (`routing_imports`): one row per import, with its version, OSM snapshot time, bounds and counts.

## Vehicles and access

Access is read from OSM tags for car, motorbike and walking separately: the mode tags (`motorcar`, `motorcycle`, `foot`), then `motor_vehicle`, `vehicle` and `access`, then a default for the road class. A road narrower than 2.5 m (`width`) is closed to cars, which is how many gallis stay open to motorbikes and walkers only. Where the tags don't settle it, access is `unknown`: a route may still use the road, at double cost, and says so in its warnings. One-way roads bind cars and motorbikes; walkers ignore `oneway` except on footways, paths and steps, or with `oneway:foot`.

Speeds are **estimates** from `routing_default_speeds_kph` and the motorbike and walking settings in `app/infrastructure/config.py`, capped by OSM `maxspeed` where it is tagged. They are not traffic data.

## Loading

`LiveNetworkProvider` loads the network from PostGIS once, in a worker thread, and keeps it in memory. Every 60 seconds it checks the latest `routing_imports` version and reloads only when a new import has landed; if that reload fails, it keeps serving the map it has. With no import, routing returns `503 ROAD_NETWORK_NOT_IMPORTED`. The 8-point demo network is used only when `ROUTING_DEMO_MODE=true`; it is never a fallback.

## Snapping

A start or end point snaps to the nearest point on a road line, found with a 250 m grid index over road segments, so a trip can begin in the middle of a block. Only roads the chosen vehicle may use count. Points snap to the largest connected part of the network when one is within reach, so a trip doesn't start on an isolated fragment. A point more than 500 m from a usable road gets `SNAP_DISTANCE_EXCEEDED`.

## A* search

The router searches junctions with A*. Each junction's priority is the cost so far plus an estimate of the cost still to go: the straight-line distance to the destination divided by the fastest speed any road allows. That estimate never overstates the true cost, so A* returns the same best route as Dijkstra while expanding fewer junctions (a test checks this on a grid). The two partial stretches at the ends of a trip are costed by the fraction of the stretch used, and a trip that starts and ends on the same stretch can travel along it directly.

FASTEST minimises estimated travel time. SAFEST multiplies each stretch's time by its verified road-condition factor (and, in demo mode only, by the simulated flood risk). There is no hazard data in live mode yet, so live routes carry `risk_score: null` and "No hazard data yet."

## Road conditions: one interface for every source

Everything that changes a road goes through one question in `app/routing/conditions.py`:
"what is the condition of this stretch, in this direction, at this time, for this vehicle?"
(`RoadConditions.condition_at` / `edge_condition`). The answer says whether the vehicle may pass
and how much slower the stretch is.

Each source turns its data into `StretchEffect`s: a stretch, a direction, a start and end time,
the vehicles it blocks and a slowdown factor. Sources have a fixed priority: `OFFICIAL` (100) >
`VERIFIED_REPORT` (50) > `CITIZEN_REPORT` (20) > `AI_MODEL` (10). Only the highest-priority source
active at that moment counts, so an official "slow but open" beats an AI "closed", and an official
closure always beats an AI "open". Citizen reports and the AI road model can plug in later by
producing effects; nothing else in the router changes.

A full closure (`CLOSED`, both directions) also blocks roads OpenStreetMap draws twice: a stretch
is blocked when at least 10 m of it runs within 3 m of the closed stretch, on the same `layer` and
with the same bridge flag, ignoring the 10 m next to each end. Pending or anonymous evidence never
closes a road; the server decides a report's source from the signed-in user, never from the request.

## Official road updates

Officials sign in at `/official` (see "Official sign-in" below) and save road updates in the
`road_updates` table, so they survive a restart:

| Type | Effect |
| --- | --- |
| Closed | Nobody may pass (or one direction only, if chosen). |
| Some vehicles only | Only the ticked vehicles may pass, e.g. motorbikes and people on foot. |
| One-way | Cars and motorbikes may only go the chosen direction; people on foot may go both ways. |
| Slow or difficult | Open, but takes 1.1 to 10 times longer (default 2). |

Each update has a cause (construction, waterlogging, flood, fallen tree, accident, landslide,
event, other), a start time (which may be in the future), an expected end, a note for staff and who
made it. Officials can edit, end early and extend; every change adds a row to
`road_update_events` with the before and after. Updates are never deleted: database triggers
refuse `DELETE` on `road_updates` and any change to `road_update_events`. An official can only
see and change their own municipality's updates; a system administrator can change any.

Selecting roads: one click selects the whole stretch between two junctions; two clicks select every
stretch on the road path between them (footpaths cost three times their length so the path stays on
the clicked road). The screen previews the exact stretches, their length and direction before saving.

The public `GET /api/v1/road-updates/public` lists active updates and those starting within 48
hours, with cause, expected end and last-updated time. It never includes staff names or notes.

The API keeps an in-memory copy of the table, reloaded every 15 seconds and immediately after any
save on this server. A save also re-checks every open trip straight away.

## Time-aware routing

A* keeps, for each junction, the estimated time the traveller arrives there. When it considers the
next stretch, it asks for that stretch's condition at departure time + that arrival time, not at
"now". So a closure that starts in two hours doesn't block a trip that passes the road in ten
minutes, but it does block a trip that leaves in two hours (`depart_at` on `/routes/plan`).
A slowdown multiplies the stretch's travel time, and later stretches are judged at the later time.

If the start or destination is on a closed road (and no open road is within 3 m), the answer is
`ORIGIN_ON_CLOSED_ROAD` or `DESTINATION_ON_CLOSED_ROAD`, naming the road and until when. The point
is never silently moved. If every path is blocked, the answer is `NO_SAFE_ROUTE`; the router then
tries departing when each blocking closure is expected to end and, if one works, returns
`details.retry_after` so the page can offer "Plan for that time instead". A blocked route is never
returned as usable.

## Live rerouting

When `/route` has a route, it opens `GET /routes/{id}/events` (Server-Sent Events). If the stream
can't stay open, the page polls `GET /routes/{id}/live` every 15 seconds instead. The server keeps
each open trip in memory, with how far along it is (from the time since departure, or from
`POST /routes/{id}/position`).

Whenever road updates change, and every 30 seconds, the server checks each open trip:

1. Walk the current route from where the traveller is now. Each road ahead is judged at the time the
   traveller will reach it. Roads already behind are ignored.
2. If a road ahead is blocked by then, the trip is marked `BLOCKED_AHEAD` and the server plans from
   the traveller's current point. The warning names the road, the cause, the expected reopening, and
   the old and new arrival times. If no route exists, it says so and suggests when to try again.
3. If nothing ahead is blocked but conditions changed, the server plans again and offers the new
   route only if it saves at least `max(REROUTE_MIN_GAIN_SECONDS, REROUTE_MIN_GAIN_FRACTION ×
   remaining time)` (defaults 120 s and 10%), so tiny gains never interrupt anyone.

The traveller chooses "Take new route" (`POST /routes/{id}/accept`) or "Keep my route"
(`POST /routes/{id}/keep`). Keeping a blocked route leaves it drawn red and labelled as unusable.
Planning, `/routes/reroute` and the live check all use the same `RoadConditions` board, so they
always agree about which roads are blocked (a test checks this).

Trips are held in the API process's memory, so run one API worker for now.

## Official sign-in

- No public sign-up. A development-only script creates a test official, and refuses to run unless
  `ALLOW_DEV_OFFICIALS=true`.
- Passwords are stored as scrypt hashes with a random salt (Python standard library), at least 10
  characters, and checked in constant time.
- Login returns a random 256-bit token. Only its SHA-256 hash is stored, with an expiry (8 hours by
  default). The browser sends it as `Authorization: Bearer …` and keeps it in `sessionStorage`.
- Five wrong passwords lock the account for 15 minutes, and one address may try 20 times in 5
  minutes. Every failure gives the same message, and an unknown username costs the same time as a
  wrong password, so attackers can't tell which usernames exist.
- Role and municipality come from the `users` row, never from the request. Citizens can't sign in
  here, viewers can't make updates (`MANAGE_ROAD_UPDATES` is for operators, supervisors and
  administrators), and changing a password ends older sessions. Logout revokes the session.
- Citizens never need to sign in to plan routes.

## API

- `POST /api/v1/routes/plan` with `origin`, `destination`, `vehicle` (`CAR`, `MOTORCYCLE`, `FOOT`),
  `mode` and optional `depart_at`.
- `GET /routes/{id}/events` (SSE), `GET /routes/{id}/live`, `POST /routes/{id}/position`,
  `POST /routes/{id}/accept`, `POST /routes/{id}/keep`.
- `POST /auth/official/login`, `POST /auth/official/logout`, `GET /auth/official/me`.
- `POST /official/road-updates/select`, `GET|POST /official/road-updates`,
  `PATCH /official/road-updates/{id}`, `POST …/{id}/end`, `POST …/{id}/extend`,
  `GET …/{id}/history`, and the public `GET /road-updates/public`.
- `GET /api/v1/routing/network`: import version, OSM date, attribution and network size.
- Demo scenarios, `/routing/risk/*` and the road layer in `/routing/context` exist only in demo mode.
