# Deploying Civix AI on one small VPS

For a demo or a pilot: one Ubuntu 24.04 server with 2 vCPU, 4 GB RAM and 40 GB disk
runs the API, the worker, PostgreSQL/PostGIS, Redis and MinIO in Docker, behind nginx
with a Let's Encrypt certificate.

## 1. Server

```
sudo apt update && sudo apt install -y docker.io docker-compose-v2 nginx certbot python3-certbot-nginx git
sudo usermod -aG docker $USER    # log out and in again
sudo ufw allow OpenSSH && sudo ufw allow 'Nginx Full' && sudo ufw enable
```

Only ports 22, 80 and 443 are open. The stack publishes the API on `127.0.0.1:8000`
alone; the database, Redis and MinIO are reachable only inside Docker.

## 2. Code and secrets

```
git clone https://github.com/b-namra/civix-ai.git /srv/civix && cd /srv/civix
cp deploy/.env.prod.example deploy/.env.prod && chmod 600 deploy/.env.prod
python3 -c "import secrets; print(secrets.token_urlsafe(32))"   # once per secret
```

Fill in every value in `deploy/.env.prod`: `POSTGRES_PASSWORD`, `MINIO_ROOT_PASSWORD`,
`REPORT_HASH_SECRET` (32+ characters), `CORS_ALLOW_ORIGINS` (your web app's origin, as
a JSON list) and `CAP_SENDER` (your domain). Compose refuses to start with a secret
missing, and the API refuses to start with a development default
(`app/infrastructure/production.py`).

## 3. Start

```
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env.prod --profile prod build
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env.prod --profile prod up -d
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env.prod --profile prod ps
```

Start-up order: the database, Redis and MinIO become healthy; `buckets` creates the
private and public buckets; `migrate` runs `alembic upgrade head`; then `api` and
`worker` start. Every long-running service has a health check (`ps` shows it).

### Road map copy folder

The API keeps a prepared copy of the road graph on disk so a restart doesn't rebuild
it (about a minute for the valley). It holds only the static map: closures and every
other live fact always come from the database. The copy is replaced by itself after a
new road import, or when the graph code or a routing setting changes.

The API runs as user `civix` (uid 10001), and `/app` in the image belongs to root, so
the default folder (`.cache/civix` under `/app`) can't be written. Point
`ROUTING_NETWORK_CACHE_DIR` in `deploy/.env.prod` at a folder that user can write.
To keep the copy across container rebuilds, use a host folder:

```
sudo mkdir -p /srv/civix/road-cache
sudo chown 10001:10001 /srv/civix/road-cache && sudo chmod 700 /srv/civix/road-cache
```

Mount it read-write into `api` (for example `- /srv/civix/road-cache:/var/cache/civix`)
and set `ROUTING_NETWORK_CACHE_DIR=/var/cache/civix`. Without a volume,
`/home/civix/.cache/civix` works too, but the copy is rebuilt after each new container.
Keep the folder private to that user: the file is a Python pickle, so nobody else may
be able to write it. If the folder can't be written, the API logs "Could not save the
prepared road network" and carries on without the copy. `ROUTING_NETWORK_CACHE_DIR=`
(empty) turns the copy off.

## 4. Seed

```
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env.prod --profile prod \
  run --rm api python scripts/seed_deploy.py --demo-accounts
```

This adds Kathmandu, Lalitpur and Bhaktapur with their office names, and, with
`--demo-accounts`, a demo operator, a demo supervisor and a demo citizen with passwords
printed once. Leave out `--demo-accounts` for a real pilot and create real staff with
the admin command:

```
docker compose ... run --rm api python -m app.security.admin \
  --username ktm-operator --role MUNICIPAL_OPERATOR --municipality-code KMC
```

Then load the road map (`scripts/import_osm.py`, see `docs/routing-architecture.md`).
The map itself is never in git.

Municipality and ward boundaries for the valley are in `data/boundaries/` (OpenStreetMap,
ODbL). Load them after the seed, in one run, as described in `data/boundaries/README.md`
and `docs/release-checklist.md` step 5. Add `--dry-run` to see what the files hold first.

### Demo data for a presentation (synthetic)

```
docker compose ... run --rm api python scripts/seed_deploy.py --demo-data
```

`--demo-data` adds made-up incidents so the map has something to show. There are 66,
spread over 14 neighbourhoods of the valley at approximate coordinates, in all six
report categories, with severity scores. Each place fills one heatmap cell. It also
adds two kinds of road report, filed by three demo reporter accounts:
- three roads near Kalanki, Koteshwor and Balkhu reported impassable, so the
  road-evidence rules mark them `LIKELY_BLOCKED`;
- two roads reported difficult once, which become `CAUTION`.

Nothing is created without the flag, and every row is labelled:
- each incident is named "demo (synthetic) ...";
- each incident's observation has `raw_payload = {"demo": true, "synthetic": true}`;
- each road report's note starts with "demo (synthetic)".

Road reports fade within a few hours, so run the command again shortly before the
demo. A second run moves the incidents' times back to recent and files the road
reports again; it adds no duplicates. The road reports need the road map imported
first. Without it, only the incidents are added.

`--remove-demo-data` deletes the demo incidents and their observations. The demo
road reports can't be deleted, because that table is append-only. They stay
labelled and stop counting within 6 hours.

## 5. nginx and TLS

`/etc/nginx/sites-available/civix`:

```
limit_req_zone $binary_remote_addr zone=civix:10m rate=10r/s;

server {
    server_name civix.example.org;
    client_max_body_size 5m;          # photos go straight to MinIO, not through the API

    location / {
        limit_req zone=civix burst=40 nodelay;
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    # Server-Sent Events (live trips, alerts, staff events): no buffering, long reads.
    location ~ ^/api/v1/(routes/[^/]+/events|alerts/events|staff/events)$ {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_buffering off;
        proxy_read_timeout 1h;
    }
}
```

```
sudo ln -s /etc/nginx/sites-available/civix /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d civix.example.org
```

`TRUSTED_PROXY_HOPS=1` (the default in `.env.prod.example`) tells the API that nginx
adds one `X-Forwarded-For` entry, so rate limits see each user's own address.

Photo uploads use signed MinIO links. For phones to upload, MinIO needs a public name
too (for example `files.civix.example.org` proxied to `minio:9000` with a larger
`client_max_body_size`) and `S3_ENDPOINT_URL` set to it; for a demo without photos
this can wait.

### Basemap tiles

The map background is one `kathmandu.pmtiles` file (about 23 MB), not in git. Build it with
`scripts/build_basemap.sh` or copy an existing one, serve it with range requests and CORS as
described in `docs/basemap.md`, then set `NEXT_PUBLIC_MAP_PMTILES_URL` (see `.env.example`) to its public
URL before building the web app. Without it
the map is blank but search and routing still work.

### Replay rain (optional)

The `/replay` demo adds historical rain from a small file fetched once from Open-Meteo
(ERA5 reanalysis at one grid point, CC BY 4.0, not a station measurement). On the server,
in the checkout:

```
uv run python scripts/fetch_replay_rain.py kathmandu_flood_2024_09_28
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env.prod --profile prod up -d
```

It writes `data/replay-rain/kathmandu_flood_2024_09_28.json` (git ignores it; a few KB).
The compose file mounts that folder read-only into the API at `/replay-rain`; set
`REPLAY_RAIN_DIR` in `deploy/.env.prod` (and in the fetch command) to use another host
folder. Without the file the replay still runs and says the rain is not loaded.

## 6. Running it

* Logs: `docker compose ... logs -f api worker`.
* Update: `git pull`, then `build` and `up -d` again; `migrate` runs first.
* Backups: `docker compose ... exec db pg_dump -U civix civix | gzip > civix-$(date +%F).sql.gz`
  daily (cron), copied off the server; MinIO's volume holds the photos.
* Photo AI (optional): put the ONNX model in `CIVIX_MODEL_DIR` and set
  `CIVIX_DAMAGE_MODEL=/models/<file>.onnx` (see `docs/photo-ai.md`); unset, reports say
  their photos were not assessed.
* Pin the image versions (`minio/minio`, `minio/mc`) to releases you have tested.
* If Redis stops answering, requests that use it (report and sign-in limits, live
  trips, live alerts) give up after `REDIS_REQUEST_TIMEOUT_SECONDS` (1 s) and answer
  as they do when Redis is down, instead of waiting. Live streams and the worker keep
  their own settings.

The security checklist for this setup is in `docs/security-checklist.md`.
