# Demo: replaying the 27–28 September 2024 Kathmandu floods

`POST /api/v1/replay/scenarios/kathmandu_flood_2024_09_28` plays the floods back on the
server's own road map: official closures appear when they were reported, synthetic
citizen reports turn roads to likely blocked and back, rain accumulates, and a car trip
from Kalanki to Koteshwor is planned again at every hour. It is a **simulation**: nothing
is stored, no live road changes, and no traveller sees it.

## What goes in, and where it comes from

| Input | Source | Public-safe because |
| --- | --- | --- |
| Official closures | Published reports that name the official source: police, as reported by Khabarhub on 28 Sept 2024 at 09:14 (Nagdhunga–Naubise, Bhimdhunga, Dharmasthali, Pharping, Kanti Highway roads). | Each closure carries the article's URL and time. The wording in the file is a paraphrase, marked as one. |
| Citizen reports | **Synthetic.** Invented for the demo, with `synthetic-citizen-N` reporters, at places news reports described as waterlogged (Balkhu, Teku's Bishnumati corridor, Tinkune). | No real person sent them, and the replay says so in `scenario.synthetic_notice`. |
| Rain | Open-Meteo historical archive (ERA5), hourly, for a point in Kathmandu, fetched by `scripts/fetch_replay_rain.py`. | Open data, CC BY 4.0. The numbers are never written into the repository. |

Sources:

* Khabarhub, "Heavy rains disrupt traffic across Kathmandu Valley, landslides block key
  routes across Nepal", 28 Sept 2024 09:14: https://english.khabarhub.com/2024/28/402008/
* Khabarhub, "Landslides, floods obstruct transport across 23 roadways", 28 Sept 2024
  18:38 (Department of Roads: all valley checkpoints shut, Tribhuvan Highway blocked):
  https://english.khabarhub.com/2024/28/402162/
* Republica, "Heavy rainfall and flood wreak havoc across Kathmandu Valley", 28 Sept 2024
  (waterlogged places): https://myrepublica.nagariknetwork.com/news/heavy-rainfall-and-flood-wreak-havoc-across-kathmandu-valley

Times of closures are when the report was **published**; the closures began earlier.
No end time was reported, so closures stay in force to the end of the replay. "Tinpiple"
and the Department of Roads' "all checkpoints" are listed under `unplaced`, because
where they are could not be placed with confidence.

## Running it

1. Import the Kathmandu map as usual (`scripts/import_osm.py`). The official closures
   are at the valley's edge, outside the default routing bounds (85.26–85.40 E,
   27.65–27.75 N); with the default bounds they appear under `scenario.off_map`, and the
   in-map changes come from the synthetic reports. To include them, import a wider
   area, for example `python scripts/import_osm.py --bbox 85.19,27.58,85.45,27.78`
   (and set `ROUTING_BOUNDS` to match so the rain grid covers it).
2. Fetch the rain once, on a machine with internet access:

   ```
   python scripts/fetch_replay_rain.py kathmandu_flood_2024_09_28
   ```

   It writes `data/replay-rain/kathmandu_flood_2024_09_28.json` (ignored by git; set
   `REPLAY_RAIN_DIR` to keep it elsewhere). Without it the replay still runs and
   `scenario.rain` says `loaded: false` and how to fetch it.
3. Play it:

   ```
   curl -X POST http://localhost:8000/api/v1/replay/scenarios/kathmandu_flood_2024_09_28 \
     -H 'Content-Type: application/json' -d '{}'
   ```

   `GET /api/v1/replay/scenarios` lists scenarios and whether their rain is loaded.
   Body options: `sample_minutes` (default 60) and `without_trip`.

## Reading the answer

* `frames[]`: one per hour and per event. Each has `stretches` (status, confidence,
  reasons and rain per road), `changed` (roads whose status changed), and `route` (the
  trip planned at that moment: duration, distance and the stretches it uses).
* `scenario.placed`: every place and the road it was snapped to (`road`, `snap_m`).
  Points are approximate; check these road names before a demo, and edit the points in
  `app/replay_scenarios/kathmandu_flood_2024_09_28.json` if a snap looks wrong.
* `scenario.off_map`, `scenario.unplaced`, `scenario.sources`, `scenario.rain`
  (provider, attribution, hours, total).

What to expect with the default map: around 06:10–08:00 on 28 September the Ring Road
at Balkhu becomes likely blocked after two independent synthetic reports (four times
slower, never closed: only officials close roads), and the trip moves off it if a
faster way exists; Teku follows; by the afternoon two "passable" reports and fading
evidence bring Balkhu back. Rain only scales the risk table's rows (a reporting-rate
heuristic, not a flood forecast); with no risk table loaded it changes no status.

Show "Weather data by Open-Meteo.com" wherever the rain appears, and say on screen that
the citizen reports are synthetic.
