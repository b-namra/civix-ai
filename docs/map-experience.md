# The /route map experience

`/route` is a phone-first map in the style of ride-hailing apps: a full-screen
map, a "Where to?" box, a choice of motorbike, car or walking, a route preview,
turn-by-turn navigation, and a banner when a road ahead closes. On screens
768 px and wider the bottom sheet becomes a side panel on the left. The page can
be installed as an app (it has a web app manifest and icons).

Nothing on it is invented: places come from our OpenStreetMap import, routes
from our routing engine, closures from officials on `/official`. There is no
live traffic data; times are estimates from typical road speeds.

## Map engine

- **Tiles:** one self-hosted [Protomaps](https://protomaps.com) PMTiles file for
  the valley (bbox `85.18,27.57,85.56,27.83`), read by MapLibre GL JS through the
  `pmtiles://` protocol with HTTP range requests. No tile server is needed: the
  file is a static asset at `frontend/public/map/kathmandu.pmtiles`.
- **Fonts and icons** are in `frontend/public/map/fonts` and
  `frontend/public/map/sprites`, copied from `protomaps/basemaps-assets`
  (fonts under the SIL Open Font Licence; icons derived from MIT-licensed
  Tangram icons). The map makes no requests to outside servers.
- **Style:** `frontend/src/features/map/style.ts` builds a light and a dark
  style from `@protomaps/basemaps`: quiet background, clear roads and labels,
  buildings in 3D from zoom 15 (OSM height where mapped, otherwise 6 m), tilt
  and rotate with two fingers or right-drag.
- **Credit:** "Protomaps © OpenStreetMap contributors" is always shown, never
  folded into an "i" button.
- `/official` uses the same engine in the dark style.

### Labels: English first, Nepali as fallback

A label uses `name:en` when OpenStreetMap has it, else a Latin-script `name`,
else the Nepali name. MapLibre can't shape Devanagari by itself (vowel signs and
conjuncts come out broken), so Nepali names use the pre-shaped `pgf:name` that
Protomaps puts in the tiles, drawn with its matching "Noto Sans Devanagari"
glyphs. I couldn't look at the result on screen while building this, so the
screenshot script saves a close-up (`phone-light-9-labels-closeup.png`). If the
Nepali names look wrong there, set `NEXT_PUBLIC_MAP_NEPALI_LABELS=off` and those
labels are hidden; English and Latin names still show.

### Installing the tile file

The tile file is too big for the code branches and is never committed to them.
It lives on the `data/osm-map` branch as `map-data/kathmandu.pmtiles`. To make it
(Windows PowerShell, with `pmtiles.exe` from go-pmtiles 1.31.2):

```powershell
$d = (Get-Date).AddDays(-1).ToString("yyyyMMdd")
.\pmtiles.exe extract "https://build.protomaps.com/$d.pmtiles" kathmandu.pmtiles --bbox=85.18,27.57,85.56,27.83
```

Then copy it into the web app (from the repository root):

```powershell
cmd /c "git show origin/data/osm-map:map-data/kathmandu.pmtiles > frontend\public\map\kathmandu.pmtiles"
```

`frontend/public/map/*.pmtiles` is in `.gitignore`. Without the file the map
background is blank and the page says so; search and routing still work. To
serve the file from somewhere else, set `NEXT_PUBLIC_MAP_PMTILES_URL`.

## Search

`GET /api/v1/places/search?q=...&lat=...&lon=...` searches the `places` table,
filled from the same OpenStreetMap extract as the road network:

```bash
uv run alembic upgrade head
uv run python scripts/import_places.py --osm-file /path/to/kathmandu-valley.osm.gz
```

It holds named areas, junctions, hospitals and clinics, schools and colleges,
police and fire stations, landmarks, bus stops and other named points, and one
entry per connected named road. With the current road-focused extract that is
8,173 places. `--download` fetches a wider extract from Overpass (shops,
offices, temples, parks and more) when your network allows it.

How a search is ranked:

1. Every name (English, Nepali, other spellings) is joined, lower-cased and
   Unicode-normalised into `search_text`, with a trigram index (`pg_trgm`).
2. Postgres finds names whose trigrams overlap the query (`word_similarity`
   at least 0.3), so "thapatali" still finds Thapathali and "वीर अस्पताल" finds
   Bir Hospital.
3. Score = trigram similarity, plus a bonus when the name starts with the query
   or a word in it does, plus a small bonus for important kinds (hospitals,
   main roads), plus a nearness bonus that fades over about 5 km when the phone
   shares its location.
4. Duplicates (the same name and kind) collapse to the nearest one.

`GET /places/nearest` names a point picked on the map ("Near Thapathali").
Recent places are kept in the browser's local storage only, never sent to the
server.

## Screens

| Screen | What it does |
| --- | --- |
| Home | Full-screen map, your location dot, "Where to?", recenter, official closures as icons |
| Search | From and To fields, instant results, "Use my location", "Choose on map", recent places |
| Choose on map | Fixed centre pin; move the map under it |
| Choose route | Motorbike, car and walk with time, distance and arrival; fastest and safer routes when they differ, with the reason |
| Preview | The route with an outline, start and end markers, official updates along it, Start |
| Navigation | Camera follows you, tilted, turned to your heading; next-turn banner; remaining time, distance, arrival; turn list |
| Reroute | When a road ahead closes: old and new arrival, Accept or Keep (the same server logic as before) |

**Safer route.** The server's safer plan avoids roads with verified condition
reports and weighs flood risk. Live mode has no flood data, so most of the time
the two plans are the same; the app then says the fastest route is also the
safest it knows of, and doesn't draw a second line.

**Turn instructions** are built in the browser from the route line and the
names of its road pieces: a step where the road name changes or the line bends
40° or more, left or right from the angle between the directions before and
after. OpenStreetMap roads without a name read "an unnamed road".

**Without GPS** the dot is placed by the server's trip clock and the screen says
the position is estimated. With GPS the phone sends its position every 10
seconds so the server checks the road still ahead from there.

## Screenshots

With the API and web app running:

```bash
cd frontend
npm run screenshots
```

It installs Playwright's Chromium the first time, then saves every screen at
390x844 and 1440x900, light and dark, in `frontend/screenshots/<time>/`. For
the reroute banner, run with `SHOT_WAIT_REROUTE=120` and close a road on the
route from `/official` while it waits.
