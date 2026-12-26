# Release checklist

How to take `integration/trust-stack` to `main` and stand up a fresh server. Run the
steps in order. Each step says what you should see; stop if you don't.

State on 23 December 2026: `integration/trust-stack` is at `813efa5` (PR #50). The
migration chain ends at `0024_staff_wards`. The security review is in
`docs/security-checklist.md`.

## 1. Merge PR #6 (citizen app) into integration: squash

PR #6 (`feat/citizen-app` → `integration/trust-stack`) holds the citizen mobile app and
web dashboard changes, `docs/phone-test.md`, a note in `docs/merge-plan.md` and a
`.gitignore` addition. It changes no backend code and adds no images: its screenshots
were removed on 23 December. A trial squash merge of its head `cf738d4` onto `813efa5`
had no conflicts (249 files), and the backend tests passed. If the branch has moved
since, look over the new commits before merging.

1. On GitHub, open PR #6, choose **Ready for review**, then **Squash and merge**.
   Title: `Citizen app: sign-in, GPS, clean photos, offline queue, My reports (EN/NE)`.
2. Check the merge locally:

   ```
   git fetch origin && git switch integration/trust-stack && git pull --ff-only
   timeout 300 python -m pytest -q tests/integration/test_my_reports.py
   timeout 300 python -m pytest -q tests/unit
   python scripts/export_openapi.py && git diff --stat docs/openapi.json   # expect no change
   ```

## 2. Merge integration into main (PR #5)

PR #5 (`integration/trust-stack` → `main`) picks up PR #6 by itself once step 1 is
done.

1. Read the PR's file list once more. It removes 53 compiled `.pyc` files that `main`
   tracks by mistake; that is intended.
2. On GitHub, open PR #5, choose **Ready for review**, then **Create a merge commit**.
   Don't squash: a merge commit keeps the history of the feature PRs behind it.
3. After the merge:

   ```
   git switch main && git pull --ff-only
   git log -1 --oneline                     # the merge commit of PR #5
   timeout 300 python -m pytest -q tests/unit
   ```

Never merge `data/osm-map` into `main`, and don't commit the map, PMTiles, datasets,
images or model weights.

## 3. Migrate a fresh database

On the server, follow `docs/deploy.md` sections 1 to 3 (packages, secrets in
`deploy/.env.prod`, build and start). The `migrate` service runs `alembic upgrade head`
before the API starts. Check it:

```
C="docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env.prod --profile prod"
$C ps                                        # db, redis, minio, api, worker healthy
$C run --rm api alembic current              # 0025_ward_access (head)
$C logs migrate | grep "Ward access"         # "0 account(s) need review" on a fresh database
```

On a database that already has staff accounts, `0025_ward_access` keeps every account's
access and lists any it couldn't classify ("Ward access needs review: account …"). Open
each one in Admin (`ward_access_review` on the account) and set its wards or make it
municipality-wide before handing the system over.

A fresh database now migrates end to end (step `0022` failed on an empty database
before PR #46).

## 4. Seed the three cities

Seed before loading boundaries, so that KMC, LMC and BMC keep their codes and office
names and the boundaries attach to them.

```
$C run --rm api python scripts/seed_deploy.py                  # real pilot
# or, for a demo:  ... seed_deploy.py --demo-accounts           (passwords printed once)
```

Create real staff with the admin command (`docs/deploy.md` section 4), or with
`POST /api/v1/admin/staff` as a system admin. To limit someone to wards, give
`ward_codes` (`docs/api-changes.md` section 25).

## 5. Load the boundaries

The boundary files are in git (`data/boundaries/`, OpenStreetMap, ODbL). One run loads the
18 municipalities of Kathmandu, Lalitpur and Bhaktapur districts and their wards, applies
`corrections.json` and unloads anything outside `service_area.json`:

```
$C run --rm api python scripts/import_boundaries.py \
  data/boundaries/kathmandu_valley_municipalities.geojson \
  data/boundaries/kathmandu_valley_wards.geojson --dry-run
$C run --rm api python scripts/import_boundaries.py \
  data/boundaries/kathmandu_valley_municipalities.geojson \
  data/boundaries/kathmandu_valley_wards.geojson
```

Expect: `18 municipalities, 227 wards`, `municipalities updated: BMC, ... KMC, ... LMC`
and the other 15 added, then `incidents whose saved ward changed: N`. KMC has 30 of its
32 wards; 24 and 25 are missing in OSM. Their area (about 0.33 km², Basantapur among it)
is all within 300 m of another KMC ward, so reports and incidents there take the nearest
KMC ward, marked `NEAREST`, never a ward of another municipality. Anything farther from
every ward would still go to KMC with "ward unknown". To save incident wards again
without an import: `$C run --rm api python scripts/refresh_incident_wards.py` (safe to
repeat).

## 6. Load the road network and places

The map file is never in git. Use the extract from the `data/osm-map` branch, a copy
of `map-data/kathmandu-valley.osm.gz`, or download a fresh one.

```
$C run --rm -v /path/to/kathmandu-valley.osm.gz:/map.osm.gz:ro api \
  python scripts/build_kathmandu_routing_data.py --osm-file /map.osm.gz --dry-run
$C run --rm -v /path/to/kathmandu-valley.osm.gz:/map.osm.gz:ro api \
  python scripts/build_kathmandu_routing_data.py --osm-file /map.osm.gz
$C run --rm -v /path/to/kathmandu-valley.osm.gz:/map.osm.gz:ro api \
  python scripts/import_places.py --osm-file /map.osm.gz
```

Before the first start, create the road map copy folder and give it to uid 10001, as in
`docs/deploy.md` ("Road map copy folder"), and set `ROUTING_NETWORK_CACHE_DIR`. Check it
after the API has loaded the map:

```
$C exec api sh -c 'ls -l "$ROUTING_NETWORK_CACHE_DIR"'
$C logs api | grep -i "prepared road network"
```

The folder should hold one `road-network-*.pickle` owned by `civix`, and the log
should not say "Could not save". The running API picks up a new road import within a
minute. For the map background,
build or copy `kathmandu.pmtiles` and serve it as in `docs/basemap.md`.

## 7. Fetch the risk table and the replay rain

On the host, in the checkout (both files are ignored by git):

```
uv run python scripts/fetch_risk_table.py                         # data/risk/road_stretch_risk.csv.gz
$C run --rm -v "$PWD/data/risk:/risk:ro" api \
  python -m app.roadevidence.risk_table /risk/road_stretch_risk.csv.gz
uv run python scripts/fetch_replay_rain.py kathmandu_flood_2024_09_28
$C up -d                                                          # API sees the replay-rain mount
```

The fetch checks the row count against the risk table's contract. Loading reports every
bad row and skips none.

## 8. Demo data (only for a presentation)

```
$C run --rm api python scripts/seed_deploy.py --demo-data
```

Every demo incident is named "demo (synthetic) ...". Run it again shortly before a
demo, because road reports fade within hours. Remove the demo incidents afterwards with
`--remove-demo-data`.

## 9. Verify

Replace `HOST` with the public address (or `http://127.0.0.1:8000` on the server).

```
curl -s HOST/health                                                       # "status": "ok", "database": "connected"
curl -s HOST/api/v1/municipalities | python3 -c "import json,sys; print(len(json.load(sys.stdin)))"   # 18
curl -s "HOST/api/v1/places/search?q=Thamel" | head -c 300                # places found
curl -s -X POST HOST/api/v1/routes/plan -H 'Content-Type: application/json' \
  -d '{"origin":{"lat":27.6935,"lon":85.2817},"destination":{"lat":27.6889,"lon":85.3420},"vehicle":"CAR"}' \
  | head -c 300                                                           # a route
curl -s HOST/api/v1/overview | head -c 300                                # areas, sources
curl -s HOST/api/v1/replay/scenarios                                      # "rain_loaded": true
```

Then with a test citizen (`POST /api/v1/auth/register`, then the token):

- A report in Thamel (27.7154, 85.3123) answers 202 with `placement.status`
  `IN_WARD`, KMC.
- A report at Ason (27.7070, 85.3098) answers `WARD_UNKNOWN`, KMC.
- A report in Banepa (27.6320, 85.5230) answers 422 `OUTSIDE_SERVICE_AREA`.

And with staff accounts:

- A supervisor sees the report in `/api/v1/staff/queue` with its ward.
- A ward-limited account sees only its wards and gets 403 on another ward's incident.
- `/api/v1/staff/events` streams (nginx must not buffer it; see `docs/deploy.md`).
- A system admin can open `/api/v1/admin/audit?format=csv`.

Delete the test citizen afterwards (`DELETE /api/v1/me` with its password).

## 10. Checked by hand

The tests can't cover these:

- **Phone test** (`docs/phone-test.md`, from PR #6): on a real Android phone with Expo
  Go, sign in, allow GPS, take a photo, send a report offline and see it go when back
  online, and check My reports shows the status and the after-photo. Also check that a
  report outside the valley shows the "outside the service area" message.
- **Nepali review**: a Nepali speaker reads every Nepali string the users see. That
  covers the app screens, the help and about pages (`/api/v1/content`), area alert
  examples, the reject reasons, the "outside the service area" message, office names
  in `scripts/seed_deploy.py`, and municipality and ward names (`वडा नं.` with
  Devanagari digits). OSM spellings vary, for example दक्षिणकाली and बूढानीलकण्ठ;
  fix wrong ones in `data/boundaries/corrections.json`.
- **Map attribution**: "© OpenStreetMap contributors" shows on the map and wherever
  boundaries are shown.
- **TLS and headers**: the site loads over HTTPS, and `curl -I` shows
  `x-content-type-options: nosniff`.
- **Backups**: one `pg_dump` (`docs/deploy.md` section 6) restores on another machine.
- **Secrets**: `deploy/.env.prod` is `chmod 600` and not in git, and the demo accounts
  are absent on a real pilot.

## Known limits at release

- Public reads and route planning rely on nginx's per-address limit
  (`docs/security-checklist.md`, item 16).
- The signed upload URL binds the file type but not its size (item 3; the fix is in a
  file owned by another agent).
- Kathmandu wards 24 and 25 have no boundary until OSM's outlines are fixed.
