# Load test

`loadtest/locustfile.py` (Locust) exercises the four paths people use most: route
planning, the map, report submission and the alert stream. This page says how to run
it and holds the results. **Run it against staging, never production**: it registers
throwaway citizens (`loadtest_…`) and files reports marked `LOADTEST`.

## What it does

| User type (weight) | Requests | Pace |
| --- | --- | --- |
| Traveller (6) | `POST /routes/plan` between two of ten valley places, car, motorcycle or foot; `GET /routing/network` | every 3 to 10 s |
| Map viewer (3) | `GET /road-updates/public`, `GET /routing/flood-prone` (a 3 km box; needs the flood-prone layer and a risk table), `GET /public/map/heatmap`, `GET /public/nearby`, `GET /routing/rain` | every 2 to 8 s |
| Reporter (1) | registers once, then `POST /observations` near a valley place | every 20 to 60 s |
| Alert listener (1) | registers, saves a 1 km area, then holds `GET /alerts/events` open for `CIVIX_STREAM_SECONDS` (60) and reconnects | continuous |

The stream shows up twice in the results: `alerts/events (connect)` (time to the
first byte) and `alerts/events (held)` (how long it stayed open; its "size" is the
number of events received). A stream that drops early is counted as a failure.

## Before a run

1. A staging server with the Kathmandu map imported, the seed municipalities
   (`scripts/seed_deploy.py`), Redis for trips, rate limits and alert streams, and the
   worker running (so alerts are actually produced).
2. Raise the abuse limits for the run, since all simulated users share the load
   generator's address: `REPORTS_PER_ACCOUNT`, `REPORTS_PER_ADDRESS`,
   `SIGNIN_ATTEMPTS_PER_ADDRESS`. Put them back afterwards.
3. `pip install -r loadtest/requirements.txt` on the load-generator machine (not the
   server).
4. Afterwards, remove the test data: users named `loadtest_…` and observations whose
   `source_provider_id` starts with `LOADTEST-`.

## Running

```
locust -f loadtest/locustfile.py --host https://staging.example.org \
    --users 200 --spawn-rate 10 --run-time 10m --headless \
    --csv loadtest/results/run1 --html loadtest/results/run1.html
```

`loadtest/results/` is ignored by git; copy the numbers into the table below.
Suggested steps: 50, 100, 200 and 400 users, 10 minutes each, so the point where
latency or errors start to climb is visible. `CIVIX_REPORTS=off` leaves reports out
(useful against a server you don't want reports on).

It was checked here only as a smoke test: 20 users for 40 seconds against a local
single-process server with the full valley map. Every path answered, except the
flood-prone layer, which was not on that branch yet. Those numbers say nothing about
capacity and are not recorded below.

## Results (fill in)

**Setup:** server (CPU, RAM), API processes and workers, database (version, size,
same host or not), Redis, map import version, risk table loaded (yes or no), limits
raised to: …, load generator (machine, location), date, git commit.

| Users | Duration | Requests/s | Failures | `routes/plan` p50 / p95 / p99 (ms) | map p95 (ms) | `observations` p95 (ms) | streams held / dropped |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 50 | 10 min | | | | | | |
| 100 | 10 min | | | | | | |
| 200 | 10 min | | | | | | |
| 400 | 10 min | | | | | | |

**Server during the run:** CPU %, memory, database connections, Redis memory, any
errors in the API or worker logs.

**What limited it first:** (CPU in the router, database, stream connections, …)

**Notes:** anything unusual (rate-limit answers counted as failures, a slow first
route while the map loads, …).
