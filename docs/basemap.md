# Basemap tiles (`kathmandu.pmtiles`)

The map reads vector tiles from one static file, `kathmandu.pmtiles`, over HTTP range
requests. There is no tile server. The file is never committed (`frontend/public/map/*.pmtiles`
is in `.gitignore`). `docs/map-experience.md` explains how the map is drawn.

## Building it

`scripts/build_basemap.sh` cuts the Kathmandu Valley (bbox `85.18,27.57,85.56,27.83`,
zoom 0 to 15) out of a public Protomaps daily build with the
[pmtiles CLI](https://github.com/protomaps/go-pmtiles/releases):

```bash
scripts/build_basemap.sh              # dry run: header and directory only, prints tile count and size
scripts/build_basemap.sh --download   # fetch, verify, write frontend/public/map/kathmandu.pmtiles
```

Options: `--date YYYYMMDD` (daily builds are only kept for a limited time; the default is
yesterday, UTC), `--source URL|PATH`, `--bbox`, `--maxzoom`, `--out`. Set `PMTILES_BIN` if
the CLI is not on `PATH`. The download goes to `kathmandu.pmtiles.part` and is moved into
place only after `pmtiles verify` passes.

Size: the file in use today (same bbox, zoom 0 to 15) is about 23 MB. The dry run prints
the exact byte count for the build you choose; check it before running `--download` on a
slow connection. `pmtiles extract` only reads the byte ranges it needs, so it downloads
roughly the size of the output, not the whole planet build.

### Alternative: planetiler from our own OSM extract

Use this when you need data newer than the Protomaps builds or want to control the layers.
It is heavier (Java 21, a few GB RAM, and the OSM extract download):

```bash
java -Xmx4g -jar planetiler.jar --osm-path=nepal-latest.osm.pbf --output=kathmandu.pmtiles \
  --bounds=85.18,27.57,85.56,27.83 --maxzoom=15 --download
```

The map style expects the Protomaps basemap schema, so build it from the
[protomaps/basemaps](https://github.com/protomaps/basemaps) planetiler profile, not the
OpenMapTiles profile. Land cover and Natural Earth layers need `--download`.

## Serving it in deployment

Whatever hosts the file must (1) answer `Range` requests with `206 Partial Content`,
(2) send CORS headers when the page and the file are on different origins, and (3) not
re-compress it (tiles inside are already gzip).

Point the web app at it with `NEXT_PUBLIC_MAP_PMTILES_URL`, for example
`https://files.civix.example.org/map/kathmandu.pmtiles`. The frontend reads it at build time,
so set it before `npm run build`, for example
`NEXT_PUBLIC_MAP_PMTILES_URL=https://files.civix.example.org/map/kathmandu.pmtiles npm run build`. Left unset, the app uses
`/map/kathmandu.pmtiles` on its own origin.

### nginx

```nginx
location = /map/kathmandu.pmtiles {
    alias /srv/civix-map/kathmandu.pmtiles;
    gzip off;                                   # already compressed; breaks range math
    add_header Accept-Ranges bytes always;      # nginx static files support Range natively
    add_header Cache-Control "public, max-age=86400" always;
    # Only needed when the web app is on another origin:
    add_header Access-Control-Allow-Origin "https://civix.example.org" always;
    add_header Access-Control-Allow-Methods "GET, HEAD, OPTIONS" always;
    add_header Access-Control-Allow-Headers "Range, If-Match" always;
    add_header Access-Control-Expose-Headers "ETag, Content-Length, Content-Range" always;
    if ($request_method = OPTIONS) { return 204; }
}
```

Do not put this behind a CDN or proxy that strips `Range` or caches `206` responses as a whole file.

### Object storage (S3, R2, MinIO)

Upload the file to a public-read (or CDN-fronted) bucket and set the bucket CORS rule:

```json
[{
  "AllowedOrigins": ["https://civix.example.org"],
  "AllowedMethods": ["GET", "HEAD"],
  "AllowedHeaders": ["Range", "If-Match"],
  "ExposeHeaders": ["ETag", "Content-Length", "Content-Range"],
  "MaxAgeSeconds": 86400
}]
```

S3 and R2 serve ranges natively. For the MinIO in our compose file, set the allowed origin
with `mc admin config set <alias> api cors_allow_origin="https://civix.example.org"` and
keep the map in the public bucket, separate from private report photos.

### Check it

```bash
curl -sI -H "Range: bytes=0-16383" -H "Origin: https://civix.example.org" "$NEXT_PUBLIC_MAP_PMTILES_URL"
```

Expect `206`, `Content-Range: bytes 0-16383/...`, and an `Access-Control-Allow-Origin` that
matches your origin. A `200` with the full length means ranges are not working.

## Licence

Map data © OpenStreetMap contributors (ODbL), tiles built with Protomaps. The file's own
metadata carries the attribution string the map already shows.
