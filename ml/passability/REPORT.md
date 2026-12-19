# Passability baseline (model 6): what was built and how far to trust it

19 Dec 2026. Code and small outputs are here; large rasters and tables are on
`D:/civix-passability/` (DEM, terrain layers, OSM stretches, features, IMERG cache).

**Bottom line.** The model separates low, flat, wide-catchment valley floor from hills,
and within the valley floor it is modestly better than chance at pointing at the places
that got reported. It is built on 34 records in 13 events, all reports, none a measured
flood and none a dry road. Use `risk` to rank places for attention. Do not read it as the
probability that a road floods, and do not read a low value as "safe".

## What was done, step by step

1. **Records (task 1).** `records.csv` held 111 records (the request said 50), now 116 with five private BIPAD rows (see Update). `public_release` is `no` for all but one row (terms unknown,
   forbidden, or quoted text). Every row has a source and a date.
2. **Terrain features (task 2).** Copernicus GLO-30 DEM (read by window, 1 arc-second).
   Per OSM road stretch: elevation, slope, HAND, upstream area, depression depth, local
   relief (TPI), distance to the nearest DEM channel, and distance to the nearest OSM
   waterway. 53,703 stretches of at most about 250 m (`osm_stretches.py`).
   HAND uses a channel network cut where more than 0.25 km2 drains, because OSM maps
   only 555 waterway lines for the whole valley and no drains. Rasters, layers and the
   feature table are on D:.
3. **Rain (task 3).** CHIRPS and the IRIDL mirror both disallow crawlers in `robots.txt`,
   so I did not use them. IMERG itself needs a login. I used IMERG daily rain through
   NASA POWER (no login, documented API): 30 points on a 0.1 degree grid, one request
   each, UTC days (UTC day D is 05:45 Nepal time on D to 05:45 on D+1). Features per
   record date: day, previous day, 3-day sum, 7-day sum, 7-day maximum. A missing day
   gives a missing sum, never a smaller number.
4. **Sentinel-1 (task 4).** Reachable without login, but **no usable labels**. No scene
   exists between 27 Sep 00:11 UTC and 2 Oct 00:19 UTC, so the flood peak is unseen; a
   change-detection rule flagged 20 pixels of 4.3 million. Details are kept in the private repository. No SAR
   label file was written, so nothing is mixed with the records.
5. **Baseline (task 5).** Logistic regression and histogram gradient boosting, below.
6. **Output (task 6).** `output/road_stretch_risk.csv.gz` with `contract.json`.

## How labels were made, and why that limits everything

A record is a problem someone reported. A road with no record is **unknown**. So this is
a positive-unlabelled problem. Positives are stretches within 400 m of an `area` record
(60 m of a `point` record) that has a coordinate: 34 records, 13 events. 77 of the 111
records have no coordinate (segments, unlocated spots, whole corridors) and the OSM
extract does not contain Pangdur, Takurche or Bhattedanda, so the 23 Kanti Lokpath
landslide records are not in the training positives at all. "Unlabelled" rows are 20,000
random (stretch, rainy-season day) pairs. A positive zone is 5 to 140 stretches wide.

## Results

All numbers are on the 34 matched records. A "hit at top q" means the record's zone
(mean model score) ranks in the top q of random zones of the same radius. Chance is q.
Intervals are 95% Wilson, and with 13 events they are wide.

**Held out by event (leave-one-event-out).** Static features and rain features:

| Model | Hit at top 10% | Top 20% | Top 30% |
| --- | --- | --- | --- |
| logistic regression, terrain | 22 of 34 (65%) | 26 (76%) | 30 (88%) |
| gradient boosting, terrain | 22 (65%) | 27 (79%) | 31 (91%) |
| logistic regression, terrain + rain | 22 (65%) | 27 (79%) | 29 (85%) |
| gradient boosting, terrain + rain | 18 (53%) | 25 (74%) | 30 (88%) |
| rule: lowest HAND | 8 (24%) | 25 (74%) | 30 (88%) |

Adding rain did not help. That is expected: rain is the same for every stretch on a date,
so it cannot say *which* stretches, and 13 events cannot teach how much rain matters.

**These flatter the model.** The same few places (Maitighar, Putalisadak) recur in 6 of 13
events, so holding out an event leaves the place in training. And random zones anywhere in
the valley box include hills, which are easy to rank below the city. The stricter test
drops every record within 1 km of the test record, and compares with random zones on the
valley floor only (below 1,450 m, slope under 8 degrees):

| Model (terrain only) | Top 10%, floor reference | Top 20% | Top 10%, any reference |
| --- | --- | --- | --- |
| logistic regression | 12 of 34 (35%, CI 22 to 52%) | 23 (68%) | 21 (62%) |
| gradient boosting | **1 of 34 (3%)** | 16 (47%) | 21 (62%) |
| rule: lowest HAND | 3 (9%) | 8 (24%) | 8 (24%) |

So only logistic regression keeps an edge over chance (10%) once place and floor are
controlled, and it is a modest one. Gradient boosting memorises places and fails on new
ones, so **`risk` uses logistic regression only**; boosting feeds `confidence` as a check.
The lowest-HAND rule is no better than chance on the floor.

**False alarm rate: not measurable.** There are no negative examples, and the Sentinel-1
attempt produced none. The share of stretches flagged is q by construction, so I report q,
not a false alarm rate. Do not quote the flag rate as one.

**Calibration (balanced "reported vs random" task, leave-one-event-out).** Brier 0.177
(logistic regression) and 0.167 (boosting) against 0.25 for always saying 0.5; AUC 0.81
and 0.85. Reliability is close to the diagonal on that task (logistic regression: score
0.07 observed 0.16, 0.29 vs 0.34, 0.49 vs 0.53, 0.73 vs 0.73, 0.87 vs 0.84). It
under-predicts at the low end. This says nothing about the chance a road floods, because
the class balance was my choice. That is why `risk` is a percentile and not a probability.

## The output table

`road_stretch_id, risk, confidence, assessed` for 53,703 stretches.
53,158 are assessed. 545 are not: 489 outside the valley box, 36 with a missing terrain
value, 20 tunnels. For those, `risk` and `confidence` are empty. `confidence` is the
agreement of the two models times min(1, events / 20), so it cannot exceed 0.65 with 13
events. It is not a probability and not an interval. `contract.json` has the full
definition, units, known limits and credits.

## Update 19 Dec 2026: more labels, same tests, rain curve

### More labels (discovery capped at one hour; it took about ten minutes)

| Source | Result |
| --- | --- |
| Dept of Roads NAVIGATE (`navigate.dor.gov.np`) | **Skipped.** `dor.gov.np/robots.txt` allows crawling, but the closure history is behind a token-authenticated API on a third-party host (`navigate-dor-api.rimes.int`). That is not openly viewable, and calling it without the app's login would be getting round that. |
| BIPAD incident register (`bipadportal.gov.np`, open JSON, no login) | 506 incidents for Kathmandu, Lalitpur and Bhaktapur, hazards flood, landslide and heavy rain, 1 Jun 2021 to 18 Dec 2026, 3 s apart. The portal serves no `robots.txt` (it returns its web app) and I found no licence or rate limit. 341 lie inside the valley box. **None records a road or bridge as destroyed or affected**; the loss fields are zero. Five name a bridge as the place of a flood or rain report. |

Added: **5 new rows** (KV-0112 to KV-0116), all private (`public_release=no`), all with a
coordinate (the BIPAD incident point, kept as `area`), all `use_for_training=no`: a flood
at a named bridge is not a statement that the road was affected, and counting it would
loosen the rule. **New usable training labels: 0.** BIPAD's incident points are
settlement-level, so it is a source of floods, not of road passability.

### Same tests, with the new labels

Rules are unchanged. `loeo_fast.py` reproduces the earlier numbers exactly (0 differences
out of every hit count), because the training labels did not change.

| Top 10% hit rate, 34 records, 13 events | Before | After | Chance |
| --- | --- | --- | --- |
| held out by event, logistic regression | 22 of 34 (65%) | 22 of 34 (65%) | 10% |
| held out by event, gradient boosting | 22 of 34 (65%) | 22 of 34 (65%) | 10% |
| strict (place held out), floor reference, logistic regression | 12 of 34 (35%) | same | 10% |
| strict, floor reference, gradient boosting | 1 of 34 (3%) | same | 10% |

**Sensitivity, not a result.** Counting the five BIPAD bridge rows as positives anyway gives
39 zones in 17 events. It moves the strict figure from 35% to 41%, well inside the interval (22 to 52%). I report it only for that; it
breaks the rule that a positive must be a road problem.

| Top 10% hit rate | Without BIPAD rows | With them |
| --- | --- | --- |
| event held out, logistic regression | 22 of 34 (65%) | 25 of 39 (64%) |
| event held out, gradient boosting | 22 of 34 (65%) | 24 of 39 (62%) |
| strict, floor reference, logistic regression | 12 of 34 (35%) | 16 of 39 (41%) |
| strict, floor reference, gradient boosting | 1 of 34 (3%) | 3 of 39 (8%) |

## Rain and reports: a reporting-rate curve, not a flood probability

A **report day** is a Nepal calendar day with at least one usable valley record
(38 such days). The curve answers: "on days with this much rain, how often did
a record exist?" My search was patchy, so a day without a record may have had a problem I
did not find. Units are millimetres of rain accumulated over the stated window. Two curves
are shown because their biases point in opposite directions.

**A. IMERG daily rain, every rainy-season day (1 Jun to 31 Oct, 2021 to 2026), 24 h.** Many
days nobody searched are counted as "no report", so rates are a **floor**. The exposure is the
larger of the two UTC days that overlap the Nepal day. **UTC-day caveat:** UTC day D runs from
05:45 Nepal time on D to 05:45 on D+1, IMERG daily comes only in UTC days, and a storm
split across 05:45 is under-counted. IMERG daily has no 3-hour window.

| 24 h rain (mm) | Days | Report days | Rate | 95% interval |
| --- | --- | --- | --- | --- |
| 0-10 | 395 | 5 | 1% | 0 to 3% |
| 10-25 | 225 | 5 | 2% | 1 to 5% |
| 25-50 | 167 | 5 | 3% | 1 to 7% |
| 50-100 | 69 | 6 | 9% | 4 to 18% |
| >=100 | 14 | 5 | 36% | 16 to 61% |

Smooth fit (logistic on log rain, cluster bootstrap by year-month): 3% at 20 mm
(1% to 5%), 7% at 50 mm
(3% to 11%), 13% at 100 mm
(6% to 20%).

**B. Babarmahal gauge (DHM via BIPAD), station-reported 3 h and 24 h accumulations, daily
maximum over the Nepal day.** Only the 7 days before each record date were downloaded, so
every "no report" day sits next to a report day: rates are a **ceiling**. Days with fewer
than 12 readings (23) are left out. The gauge is one point in central
Kathmandu; a report elsewhere or dated after the rain can fall on a low-rain day, which is why
10 report days sit in the 0 to 10 mm bin.

| 24 h rain (mm) | Days | Report days | Rate | 95% interval |
| --- | --- | --- | --- | --- |
| 0-10 | 92 | 10 | 11% | 6 to 19% |
| 10-25 | 48 | 4 | 8% | 3 to 20% |
| 25-50 | 24 | 5 | 21% | 9 to 40% |
| 50-100 | 21 | 11 | 52% | 32 to 72% |
| >=100 | 5 | 5 | 100% | 57 to 100% |

| 3 h rain (mm) | Days | Report days | Rate | 95% interval |
| --- | --- | --- | --- | --- |
| 0-5 | 114 | 17 | 15% | 10 to 23% |
| 5-15 | 44 | 6 | 14% | 6 to 27% |
| 15-30 | 16 | 2 | 12% | 4 to 36% |
| >=30 | 16 | 10 | 62% | 39 to 82% |

Reading it: reports are rare below about 25 mm in 24 h, and rise steeply from 50 mm; in the
3 h gauge data the rate is flat near 13 to 15% until a 3 h total of about 30 mm, then jumps
(10 of 16 days). Every interval is wide, and the report days cluster in 13 events. Do not turn
these rates into "the chance a road floods": they depend on how many reports I found.

## What this model can and cannot claim (for the viva)

**It can claim:**
- It ranks road stretches in the valley by how much their terrain resembles the places where
  road and street problems were *reported* (low, flat, large upstream area, close to drainage).
- That ranking beats chance when tested on events and places it never saw: with the place and
  the valley floor controlled, about 1 in 3 reported zones land in the top 10% (35%, interval
  22 to 52%, against 10% by chance), and about 2 in 3 in the top 20%.
- It is reproducible: the data, the code, the tests and the numbers are in the repository, and
  an independent re-run matched the first run exactly.

**It cannot claim:**
- **That a road will flood, or is safe.** `risk` is a relative index: a percentile among
  assessed stretches. It is not a probability. A low value means "looks less like the reported
  places", not "dry". There are no negative examples in the data, so a false alarm rate does
  not exist and I do not quote one.
- **Anything about today's rain.** The table ignores rain. Adding rain did not improve the
  held-out hit rate, and 13 events cannot teach how much rain matters. The rain curve above is
  a reporting rate, not a model of flooding.
- **Anything about hill roads or landslides.** The Kanti Lokpath landslide records are not in
  the positives because the OSM extract lacks their places. Gradient boosting failed on new
  places (1 of 34 at the top 10% on the valley floor), so it is not used for `risk`.
- **Anything for rows marked `assessed: false`.** Their `risk` and `confidence` are empty on
  purpose: outside the valley box, tunnels, or a missing terrain value (545 of 53,703).
- **High certainty.** `confidence` is model agreement times min(1, events / 20). With 13 events
  it cannot exceed 0.65. It is not an interval.
- **That the labels are ground truth.** They are reports from news and the BIPAD register, placed
  by locality at best (400 m zones), clustered in central Kathmandu, and not yet checked by a person.

**If asked "so what is it for?"** Triage: where to look first and where to put sensors, drains
and citizen-report prompts. Not a warning system until it has negatives and a person has checked
the labels.

## Weaknesses to fix, in order of value

1. **More coordinates.** 77 of 111 records cannot be placed. A gazetteer of valley place
   names, or the routing branch's ids, would let segment records join.
2. **Hill roads.** Extend the OSM extract south to include Bagmati Rural Municipality, or
   there are no landslide labels at all.
3. **Real negatives.** Vehicle traces or citizen "passable" reports. Without them nothing
   here can measure false alarms.
4. **Rain per stretch.** One IMERG cell is 10 km. Hourly gauge data (see `rainfall/`)
   plus river levels would help, but need more event days than 13.
5. **Mapped drains.** OSM has none, and city waterlogging follows drains.

## Reproduce

```sh
python ml/passability/fetch_dem.py      # DEM window to D:
python ml/passability/osm_stretches.py  # stretches and waterways
python ml/passability/terrain.py        # slope, HAND, upstream area
python ml/passability/features.py       # per-stretch table
python ml/passability/fetch_imerg.py    # IMERG, 30 requests
python ml/passability/matching.py       # records to stretches
python ml/passability/loeo.py           # event-held-out results
python ml/passability/loeo_spatial.py   # place-held-out results
python ml/passability/calibration.py
python ml/passability/predict.py        # table + contract.json
cd ml/passability && python -m unittest test_passability
```

`terrain.py` patches `numpy.in1d` because pysheds 0.5 still calls it. Credits: Copernicus
DEM GLO-30 (c) DLR, Airbus, ESA, EU; OpenStreetMap contributors (ODbL); NASA GPM IMERG via
NASA POWER; Contains modified Copernicus Sentinel data 2024.
