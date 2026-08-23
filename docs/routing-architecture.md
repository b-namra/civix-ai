# Flood-aware routing architecture

Phase 2 adds a directed routing domain without putting a city-sized graph or routing algorithm in the browser.

## Request flow

`POST /api/v1/routes/plan` and `/routes/compare` validate coordinates and nowcast frame, then call the routing service. The service resolves active evidence, asks a `RoutingEngine` for a candidate, and audits the result before returning typed GeoJSON, segments, warnings, explanations, provenance, and freshness.

The in-memory engine is a deterministic development implementation. It uses directed Dijkstra, respects one-way edges, and snaps only to routable nodes within the configured distance. The engine abstraction is the boundary for a production PostGIS/pgRouting implementation backed by `routing_nodes` and `routing_edges`.

## Safety invariants

- A closure applies to `physical_segment_id`, so both directions and parallel edge records are blocked.
- Every candidate is checked geometrically against hard-blocked road geometry using a 20 m local-projection buffer.
- If a candidate intersects a blocked segment, that segment is removed and routing retries up to six times.
- If no valid candidate exists, the API returns `NO_SAFE_ROUTE`; it does not silently return a hazardous route.
- A citizen report is always `PENDING`. Clients cannot set verification status.
- Evidence has an expiry time and is excluded when stale.

Fastest mode minimizes travel seconds. Safest mode multiplies travel time by a configurable flood-risk and road-condition penalty. It is a transparent weighted heuristic, not a claim of hydrodynamic optimization.

## Rerouting and data modes

`POST /routes/reroute` checks whether newly active hard blocks intersect the previous route. Unaffected routes are retained; affected routes are recalculated from recorded inputs. The deterministic `BALKHU_CLOSURE` scenario demonstrates this and is explicitly labelled simulated.

- `demo`: deterministic topology, risk, evidence, and navigation fixtures labelled `SIMULATED_DEMO` or `MODELLED_DEMO`.
- `live`: the frontend calls FastAPI. A production PostGIS/pgRouting engine can replace the in-memory engine behind the existing abstraction.
