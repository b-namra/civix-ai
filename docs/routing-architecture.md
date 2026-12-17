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

## Closures

Only verified `IMPASSABLE` evidence closes a stretch, which blocks both directions. A report from the browser can't name its own source, confidence or status: the server records it as a `PENDING` citizen report, and pending evidence never closes a road, whatever it claims. Roads that only share a junction with it stay usable, so a trip starting beside a closure finds its detour instead of failing.

Some OSM data draws the same road twice. A stretch is also blocked when at least 10 m of it runs within 3 m of the closed stretch, on the same `layer` and with the same bridge flag, ignoring the 10 m next to each end of the closed stretch. A parallel road a lane away, a bridge over the closed road and a road underneath it are not blocked. If every path is blocked, the answer is `NO_SAFE_ROUTE`; a hazardous route is never returned silently. Planning and `/routes/reroute` both ask `RoadNetwork.blocked_segment_ids` which stretches are blocked, so they can't disagree about a road.

## API

- `POST /api/v1/routes/plan` with `origin`, `destination`, `vehicle` (`CAR`, `MOTORCYCLE`, `FOOT`) and `mode`.
- `GET /api/v1/routing/network`: import version, OSM date, attribution and network size.
- Demo scenarios, `/routing/risk/*` and the road layer in `/routing/context` exist only in demo mode.

Road evidence is still kept in memory, and the routing endpoints have no login yet.
