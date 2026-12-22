# Evaluation: what each AI part claims, how it was tested, and its limits

Civix AI has two trained models, one model that is wired in but not yet measured, and
several rule-based parts that are often mistaken for AI. This page keeps them apart
and gives each one's numbers as measured, with what they do **not** show.

Full reports:

* Road-damage detector: [ml/photo/RDD_BASELINE.md](https://github.com/b-namra/civix-ai/blob/ml/photo-ai/ml/photo/RDD_BASELINE.md) (branch `ml/photo-ai`)
* Flood-prone ranking (passability model): [ml/passability/REPORT.md](https://github.com/b-namra/civix-ai/blob/ml/passability-public/ml/passability/REPORT.md) (branch `ml/passability-public`)

| Part | Kind | Status in the app | Measured on Kathmandu? |
| --- | --- | --- | --- |
| Road-damage detector (YOLO11n) | trained model | runs in the worker when `CIVIX_DAMAGE_MODEL` is set | no human-labelled Kathmandu test yet |
| Problem-type classifier (EfficientNet-B0) | trained model | trained baseline, **not wired into the app** | no |
| Flood-prone ranking (logistic regression) | trained model | loaded from `ROAD_RISK_TABLE_FILE`, shown as "flood-prone (relative)" | yes, on 34 reported records |
| Report-text matcher (multilingual sentence model) | pretrained model, not trained here | optional, off by default | not yet (model couldn't be downloaded in the build environment) |
| Road-evidence verdicts | rules | always on | replayed on one past flood; weights not calibrated |
| Duplicate fusion | rules | always on | unit and integration tests; not measured on real duplicates |
| Rain thresholds | heuristic from data | always on when the rain feed works | derived from report days, not floods |

## 1. Road-damage detector (photo AI)

**Claims.** Given a report photo, it draws boxes for four kinds of road damage
(longitudinal, transverse and alligator cracks, potholes). In the app, a pothole or
alligator crack on a road-linked report counts as weak evidence of a "difficult" road;
cracks alone say nothing about getting through.

**How it was tested.** YOLO11n (COCO-pretrained) trained for 19 epochs on 17,705
public RDD2022 photos (India, Japan, Czech), judged on the RDD **India** validation
split (1,394 photos, 1,221 boxes), cut into blocks so no neighbouring frame was trained
on. A box counts when it overlaps a real box by IoU ≥ 0.5 with the right class.

| Class | Val boxes | F1 at 0.25 | mAP50 |
| --- | --- | --- | --- |
| longitudinal crack | 274 | 0.18 | 0.24 |
| transverse crack | 20 | 0.00 | 0.06 |
| alligator crack | 344 | 0.55 | 0.56 |
| pothole | 583 | 0.45 | 0.42 |
| **average** | 1,221 | **0.30** (precision 0.72, recall 0.24) | **0.32** (mAP50-95 0.14) |

**Limits.**

* It has **not seen a Kathmandu street** in that number. The Kathmandu Mapillary
  labels used for fine-tuning and a false-alarm test were drawn by an AI assistant and
  **not audited by a person** (0 of 336 checked), so any Mapillary number measures
  agreement with the AI's labels, not truth. A human-labelled phone-photo test is
  planned ([PHONE_PHOTOS.md](https://github.com/b-namra/civix-ai/blob/ml/photo-ai/ml/photo/PHONE_PHOTOS.md)); no result is in the repository yet.
* It is cautious: when it draws a box it is usually right, but it finds about a
  quarter of the damage. Thin cracks are weak; the transverse-crack number is noise
  (20 validation boxes).
* The checkpoint was chosen on the same split it is scored on, and RDD's test labels
  are unpublished, so the true score is probably a little lower.
* What the app does with it limits the harm: photo weight is capped, a photo alone
  never makes a road "likely blocked", and only officials close roads
  ([photo-ai.md](photo-ai.md)).

## 2. Problem-type classifier (not in the app)

A baseline EfficientNet-B0 classifier (waterlogging, road damage, garbage) on public
datasets: test F1 0.997, 0.695 and 0.990. The waterlogging and garbage numbers
**cannot be tested for source shortcuts**: no source has a meaningful number of both
yes and no photos, so the model may be recognising the dataset rather than the
problem. Road damage has no such problem (one source), but its attention maps often
fall on vehicles or sky, and its scores are overconfident. It is not used by the app,
and its numbers should not be quoted as performance ([BASELINE.md](https://github.com/b-namra/civix-ai/blob/ml/photo-ai/ml/photo/BASELINE.md)).

## 3. Flood-prone ranking (passability model)

**Claims.** It ranks road stretches in the valley by how much their terrain resembles
places where road problems were *reported* (low, flat, large upstream area, close to
drainage). `risk` is a **percentile among assessed stretches, not a probability**.
The app shows it as "flood-prone (relative)" and lets it add a little caution only
while it rains.

**How it was tested.** Logistic regression on terrain features (Copernicus DEM: HAND,
slope, upstream area, depression, distance to channels and OSM waterways) for 53,703
OSM stretches, with 34 reported records from 13 events as positives and random
(stretch, rainy day) pairs as unlabelled. Held out by event, and, more strictly, with
every record within 1 km removed and compared only with random zones on the valley
floor.

| Test (top 10% of stretches, chance = 10%) | Hits |
| --- | --- |
| held out by event | 22 of 34 (65%) |
| strict: place held out, valley-floor reference | **12 of 34 (35%, 95% interval 22 to 52%)** |
| same strict test, gradient boosting | 1 of 34 (3%): fails on new places, so not used for `risk` |
| rule "lowest HAND" | 3 of 34 (9%): no better than chance |

**Limits.**

* No negatives (no record of a dry road), so a **false-alarm rate does not exist**;
  a low value means "looks less like reported places", not "safe".
* Rain didn't help (it is the same for every stretch on a day, and 13 events can't
  teach how much it matters), so the table ignores rain; the app adds rain only as a
  reporting-rate scale.
* Labels are reports placed by locality (400 m zones), clustered in central
  Kathmandu, not checked by a person; hill roads and landslides are missing.
* `confidence` is model agreement × min(1, events / 20), capped at 0.65; it is not an
  interval.
* In the app, the table is keyed by OSM way parts, so each map stretch takes the
  riskiest part of its OSM ways: 84% of the full valley map's stretches match, and the
  match errs toward "flood-prone".

## 4. Report-text matcher (duplicate reports)

**Claims.** It scores how similar two report descriptions are, in Nepali and English,
with a pretrained multilingual sentence model (`intfloat/multilingual-e5-small` by
default), and adds that as **one signal** to duplicate fusion. Text alone scores at
most 0.79, below fusion's 0.80 corroboration level, so it can never merge reports on
its own or override a merge distance.

**How it was tested.** Unit tests show it stays under the corroboration level, combines
with photo similarity, turns itself off if the model can't load, and that identical
text 120 m apart still goes to a person. `scripts/eval_duplicate_matcher.py` reports
precision and recall on `evaluation/duplicates/pairs_synthetic.jsonl`: **60 synthetic
pairs** (35 same, 25 different, two-thirds of the negatives deliberately hard).

**Numbers.** The model itself is **not yet measured**: the model host was blocked in
the build environment. For comparison only, a character 3-gram baseline (no model)
scores a best F1 of 0.53 on the set (precision 0.50, recall 0.57 at 0.32); it can't
match Nepali against English at all. The configured threshold (0.88) is a starting
guess until the script is run with the model.

**Limits.** 60 hand-made pairs are a smoke test, not a benchmark. The real measure is
staff merge and split decisions once there are enough of them.

## 5. Road-evidence verdicts (rules, not AI)

**Claims.** Each road stretch gets one status from fixed rules: only officials close a
road; two independent signed-in citizens can make it "likely blocked"; photos and the
risk table can only add caution; evidence fades with time; every verdict lists its
reasons.

**How it was tested.** Unit tests for each rule (one person can't block a road, five
accounts behind one address count once, a photo can't close a road, the risk table
does nothing without rain or with the feed down), and a replay of the 27–29 September
2024 floods built from published official reports ([demo-replay.md](demo-replay.md)):
the demo trip is sent round the Bishnumati corridor once the police report applies
(about 5.2 → 7.4 minutes).

**Limits.** All weights in `rules.Params` are **uncalibrated first guesses**. The replay
shows the rules behave as designed on one event; it is not an accuracy measurement.
Its citizen reports are synthetic, and no closure order inside the Ring Road area was
found for those dates.

## 6. Duplicate fusion (rules)

Category, distance, time, road and photo or text similarity, each weighted; an
auto-merge needs the same category, closeness within a per-kind distance (5 m for a
point problem, 15 m for an object, 40 m for an area) and, for point problems, a
matching road or photo. Tested with unit and integration tests, including staff merge,
undo and split. **Not measured** on real duplicate reports; the distances are first
guesses.

## 7. Rain thresholds (heuristic)

30 mm in 3 h and 50 mm in 24 h come from the passability report's reporting-rate
curves: on the Babarmahal gauge, report days jump from about 13–15% of days to 62%
past 30 mm in 3 h, and rise steeply past 50 mm in 24 h. These say how often a report
existed, **not the chance of flooding**, and depend on how many reports were found.
The app uses them only to scale the risk table and to send rain alerts worded as a
reporting-rate heuristic.

## What would make these numbers stronger

1. A person-labelled Kathmandu photo test for the detector.
2. Real negatives for the flood-prone ranking (citizen "passable" reports, vehicle
   traces).
3. Staff merge and split decisions as labelled duplicate pairs.
4. Calibrating `rules.Params` against those decisions and against official closures.
