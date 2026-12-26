# Demo: replaying the 27–29 September 2024 Kathmandu floods

`POST /api/v1/replay/scenarios/kathmandu_flood_2024_09_28` plays the floods back on the
server's own road map: official road reports appear when they were published, synthetic
citizen reports turn roads to likely blocked and back, rain accumulates, and a car trip
from Sorhakhutte to Teku is planned again every hour. It is a **simulation**: nothing is
stored, no live road changes, and no traveller sees it.

## What goes in, and where it comes from

| Input | Source | Public-safe because |
| --- | --- | --- |
| Official road reports | Only published reports that name an official source (police, the Department of Roads). Summarised in our own words; no text is quoted. | Each item lists its sources (publisher, time, URL). |
| Press reports | Published reports that name no official. Each counts as one unofficial voice, so alone it can never make a road likely blocked. | Same: sources listed, own words. |
| Citizen reports | **Synthetic.** Invented for the demo, with `synthetic-citizen-N` reporters, at places news reports described as waterlogged (Balkhu, Teku, Tinkune). | No real person sent them, and the replay says so in `scenario.synthetic_notice`. |
| Rain | Open-Meteo historical archive (ERA5), hourly, fetched by `scripts/fetch_replay_rain.py`. | Open data, CC BY 4.0. The numbers are never written into the repository. It is ERA5 reanalysis (a model, not a station measurement) at one grid point near Kathmandu. |

### Kinds of official item

No source we found reports a formal **closure order** for a road inside the Ring Road
area on these dates. What officials did say comes in three kinds, and the replay treats
them differently:

| `official_kind` | Meaning | Effect in the replay |
| --- | --- | --- |
| `CLOSED` | A closure order. | CLOSED (not used in this scenario: none was found). |
| `REPORTED_IMPASSABLE` | An official said vehicles couldn't use the road, or that it was under water. | Blocked for all vehicles (CLOSED). |
| `DISRUPTED` | An official reported traffic disruption. | CAUTION (slower), not closed. |

### The items, and how many are inside the default map area

Default routing area: 85.26–85.40 E, 27.65–27.75 N.

| Item | Kind | Who said it | Published | Inside default area |
| --- | --- | --- | --- | --- |
| Bishnumati corridor road, Kalimati–Teku | REPORTED_IMPASSABLE | Police (Republica; Desh Sanchar) | 28 Sep, 11:30 | Yes, placement inferred |
| Bagmati corridor road, around Teku and Thapathali | REPORTED_IMPASSABLE | Police (Republica; Desh Sanchar) | 28 Sep, 11:30 | Yes, placement inferred |
| Kirtipur | DISRUPTED | Kathmandu police (Ratopati) | 29 Sep, as of 09:00 | Yes |
| Swayambhu | DISRUPTED | Kathmandu police (Ratopati) | 29 Sep, as of 09:00 | Yes |
| Balaju | DISRUPTED | Kathmandu police (Ratopati) | 29 Sep, as of 09:00 | Yes |
| Nagdhunga–Naubise, Bhimdhunga, Dharmasthali, Pharping, Kanti Highway | REPORTED_IMPASSABLE | Police (Khabarhub) | 28 Sep, 09:14 | No (valley edge) |
| Chobhar gate (press) | IMPASSABLE report | No official named (Ratopati) | 29 Sep, 09:00 | Yes |
| Jagati–Kamalbinayak, Bhaktapur (press) | IMPASSABLE report | No official named (Kathmandu Post) | 28 Sep | No |

So inside the default area: **0 closure orders, 5 official reports** (2 of them with an
inferred placement, 3 traffic disruptions) **and 1 press report**. The scenario answer
gives the same numbers in `scenario.counts`.

The two corridor items are "inferred" because the sources describe the corridor roads
along the Bagmati and Bishnumati, not one spot. Each is placed with `along`: every
stretch of the map's own road with that name (Bishnumati Track Road; Bagmati Corridor
Yela Marga) within 1.5 km of the point, capped at 60 stretches. `placement_note` says so
on every such item.

Times are when the report was **published** (or the time the report itself gives); the
problems began earlier. No end time was reported, so items stay in force to the end of
the replay. Items that could not be placed (Tinpiple, the Department of Roads'
statement that all valley checkpoints were shut, Balaju–Mudkhu with no start time, Sankhu) are listed under `unplaced`.

Sources:

* Khabarhub, 28 Sept 2024 09:14 (police: valley-edge roads impassable):
  https://english.khabarhub.com/2024/28/402008/
* Khabarhub, 28 Sept 2024 18:38 (Department of Roads: checkpoints shut, Tribhuvan
  Highway blocked): https://english.khabarhub.com/2024/28/402162/
* Republica, 28 Sept 2024 (police: roads along the rivers submerged):
  https://myrepublica.nagariknetwork.com/news/heavy-rainfall-and-flood-wreak-havoc-across-kathmandu-valley
* Desh Sanchar, 28 Sept 2024 11:30 (police: river-corridor roads mostly closed):
  https://english.deshsanchar.com/heavy-rainfall-causes-widespread-road-blockages-across-nepal-bagmati-province-most-affected/
* Ratopati, 29 Sept 2024 (Kathmandu police: disruption at Kirtipur, Swayambhu, Balaju and
  elsewhere as of 9 AM): https://english.ratopati.com/story/35082
* The Kathmandu Post, 28 Sept 2024 (Jagati–Kamalbinayak road):
  https://kathmandupost.com/visual-stories/2024/09/28/swollen-rivers-inundate-settlements-in-kathmandu-valley

## The demo trip

Sorhakhutte to Teku by car. On the Kathmandu map its normal fastest route runs along the
Bishnumati corridor road (12 of the corridor's stretches), and `scenario.trip_check`
confirms it: `crosses_affected_road: true`, with the stretches and places it crosses.
Checked on the full valley import: about 5.2 minutes until 11:30 on 28 September, then
about 7.4 minutes once the police report on the corridor roads takes effect and the trip
is sent round it.

## Running it

1. Import the Kathmandu map as usual (`scripts/build_kathmandu_routing_data.py
   --osm-file …`). The valley-edge items are outside the default routing area and appear
   under `scenario.off_map`; to include them, import a wider area (for example
   `--bbox 85.19,27.58,85.45,27.78`, with `ROUTING_BOUNDS` to match).
2. Fetch the rain once, on a machine with internet access:

   ```
   python scripts/fetch_replay_rain.py kathmandu_flood_2024_09_28
   ```

   It writes `data/replay-rain/kathmandu_flood_2024_09_28.json` (ignored by git; set
   `REPLAY_RAIN_DIR` to keep it elsewhere). Without it the replay still runs and
   `scenario.rain` says `loaded: false` and how to fetch it.

   **On a deployed server** (`docs/deploy.md`), run the same command once in the repository
   checkout, on the host, not in a container:

   ```
   uv run python scripts/fetch_replay_rain.py kathmandu_flood_2024_09_28
   ```

   The file lands in `data/replay-rain/` of the checkout. `deploy/docker-compose.prod.yml`
   mounts that folder read-only into the API at `/replay-rain` and sets `REPLAY_RAIN_DIR`
   there; to keep the files elsewhere, set `REPLAY_RAIN_DIR` in `deploy/.env.prod` to that
   host folder and run the fetch with the same variable
   (`REPLAY_RAIN_DIR=/that/folder uv run python scripts/...`). It is a few KB. The file is
   read each time a scenario is played, so it needs no restart. (After pulling the compose
   change, run `up -d` once so the API container gets the mount.)
3. Play it:

   ```
   curl -X POST http://localhost:8000/api/v1/replay/scenarios/kathmandu_flood_2024_09_28 \
     -H 'Content-Type: application/json' -d '{}'
   ```

   `GET /api/v1/replay/scenarios` lists scenarios and whether their rain is loaded.
   Body options: `sample_minutes` (default 60) and `without_trip`.

## Reading the answer

* `frames[]`: one per hour and per event. Each has `stretches` (status, confidence,
  reasons and rain per road), `changed`, and `route` (the trip planned at that moment).
* `scenario.placed`: every item, the road it was snapped to (`road`, `snap_m`) and, for
  road-wide items, `stretch_ids`.
* `scenario.counts`: official items in total and inside the default area, closure orders
  and inferred placements inside it, and press reports.
* `scenario.trip_check`: whether the trip's normal route uses an affected road.
* `scenario.off_map`, `scenario.unplaced`, `scenario.sources`, `scenario.rain`.

The rain is Open-Meteo's ERA5 reanalysis (a model of the atmosphere) at the one grid
point nearest Kathmandu, hourly; the fetched file records the grid point it actually used (`model_point`). It is
not a rain-gauge or station measurement, and it is licensed CC BY 4.0, so credit it.

Rain only scales the risk table's rows (a reporting-rate heuristic, not a flood
forecast); with no risk table loaded it changes no status. Show "Weather data by
Open-Meteo.com" wherever the rain appears, and say on screen that the citizen reports
are synthetic.
