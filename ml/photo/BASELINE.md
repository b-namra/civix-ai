# Baseline problem-type model (2026-12-18)

A **baseline**: the first honest number, not the final model. EfficientNet-B0,
224 px, 15 epochs (5.9 min), best epoch chosen on the validation set (epoch 4,
macro F1 0.909). Test photos were used once, afterwards. Numbers:
[results/baseline_metrics_test.json](results/baseline_metrics_test.json),
training log: [results/baseline_train.log](results/baseline_train.log).
Threshold 0.5 for every class, not tuned.

Trained: waterlogging, road damage, garbage. Not trained (`assessed: false`):
construction, fallen tree, `none`, water depth, passability.

**All scores are on public datasets, not on Kathmandu.** They say nothing yet
about local performance.

## Test scores

| Class | Test photos (yes / no) | Precision | Recall | F1 |
|---|---|---|---|---|
| waterlogging | 452 / 40 | 1.000 | 0.993 | 0.997 |
| road damage | 164 / 210 | 0.761 | 0.640 | 0.695 |
| garbage | 52 / 25 | 1.000 | 0.981 | 0.990 |

## Per source: can we tell if the model uses a shortcut?

A class can be checked for a source shortcut only inside a source that has both
yes and no test photos. Most cannot:

| Class | Source | yes / no | Result |
|---|---|---|---|
| waterlogging | STURM | 385 / 0 | 385 of 385 correct (yes only) |
| waterlogging | Roadway Flooding | 66 / 0 | 64 of 66 correct (yes only) |
| waterlogging | pLitterStreet | 0 / 4 | 4 of 4 correct (no only) |
| waterlogging | RDD India | **1 / 36** | 35 of 36 "no" correct; the single "yes" was missed (p = 0.12) |
| road damage | RDD India | 164 / 210 | the only source: P 0.76, R 0.64 |
| garbage | pLitterStreet | 52 / 0 | 51 of 52 correct (yes only) |
| garbage | RDD India | 0 / 25 | 25 of 25 correct (no only) |

**Waterlogging: cannot be tested.** No source has a meaningful number of both
yes and no photos. The one same-source test (RDD India, 1 yes) is a single
photo and proves nothing. A rule that ignores the photo and answers by source
alone ("STURM or Roadway Flooding = yes, anything else = no") scores F1 0.999,
higher than the model's 0.997. So the score cannot tell us whether the model
reads water or reads the source.

**Garbage: cannot be tested.** Test "yes" are all pLitterStreet and test "no"
are all RDD India. The source-only rule scores F1 1.000.

**Road damage: the shortcut risk does not apply**, because all labelled photos
come from one source. The weak score is real, and has other causes (below).

Hints from the heatmaps (not proof):

- **Waterlogging looks at the car.** In the correct "yes" pictures the model's
  attention sits on the vehicle body. STURM photos are tight crops of cars in
  water; the "no" photos are wide dashcam road scenes. "A car filling the
  frame" fits the labels as well as "water" does.
- The model is least sure on wide flooded-road scenes (2 Roadway Flooding
  misses, p = 0.28 and 0.31), which look most like what citizens will send.
- **Garbage looks at the litter pile** in nearly every correct "yes" picture,
  which is encouraging. But a litter pile photo is also easy to tell from an
  RDD dashcam frame by style alone, so this does not remove the doubt.
- **Road damage attention is often on vehicles, sky or the dashboard edge**, not
  on cracks. Many wrong predictions show roads with no damage visible at
  224 px. Likely causes (not yet checked): cracks are tiny after shrinking to
  224 px, and a "no" only means "nobody annotated damage here", so some "no"
  photos may contain damage.

## Calibration (do the percentages mean what they say?)

| Class | ECE (0 is perfect) | Brier | Note |
|---|---|---|---|
| waterlogging | 0.016 | 0.005 | looks calibrated, but 441 of 492 photos sit in the 0.9-1.0 bin, so there is little to measure |
| garbage | 0.022 | 0.007 | same: 77 photos only |
| road damage | **0.114** | 0.185 | overconfident at both ends: photos scored 0.9-1.0 are damaged only 85% of the time; photos scored below 0.1 are still damaged 14% of the time |

## Worst mistakes

Listed with file names in the JSON (`worst_mistakes`). The most confident
errors: road damage photos labelled "yes" scored 0.001-0.006, and one labelled
"no" scored 0.992. Open them before deciding the label or the model is at
fault. Waterlogging has 3 errors in total and garbage 1.

## Pictures

Heatmaps (Grad-CAM) are in `D:\civix-photo-data\runs\gradcam\`, not in git
because they contain dataset photos. Per class: "right" = 10 random correct
predictions (random, so not hand-picked); "wrong" = the 10 most confident
errors (waterlogging has only 3 errors and garbage 1, so those sheets show
fewer). Left = photo, right = where the network looked.
Grad-CAM = which parts of the image raised the score for that class.

## Getting more "no" photos from the same sources as the "yes" photos

Nothing below has been downloaded. The goal is for each source to hold both
answers, so the model cannot get away with learning the source.

1. **STURM Level 0 (already on disk, 1,212 photos).** Same collection and crop
   style as the STURM "yes" photos, with the car's wheels clear of water. The
   earlier session excluded them because "wheels clear" does not mean "dry road".
   Proposal: check them by eye (a sample first) and label the clearly dry ones
   `waterlogging = no`. Needs no download.
2. **Roadway Flooding**: check the dataset's own page or paper for the source
   videos or places. If dry frames from the same cameras or locations exist,
   ask before downloading. If not, we can only look for similar dry rural roads
   from other CC BY sources.
3. **RDD India photos that show flooding** (the single test "yes", and similar
   ones in train): look through RDD India for wet or muddy roads and label them
   `waterlogging = yes`. These are "yes" photos from the "no" source, the other
   way round, and cost nothing. Same for the few litter piles.
4. **Garbage "no" in pLitterStreet's style**: pLitterStreet photos have
   annotations only where litter exists; frames of the same streets from the
   same camera without a litter annotation, but checked by eye, would be same-source
   "no". Needs a look at whether the download contains such frames.
5. **Our own Kathmandu photos**, taken as pairs: the same street with and without
   the problem. This is the strongest fix and the only real test of local
   performance.

Also useful: after any new data, check the road damage "no" labels by eye on a
sample, since 14% of the lowest-scored photos are labelled damaged.

## Export

`export_onnx.py` writes `problem_types.onnx` (15 MiB) and `problem_types.json`
into `D:\civix-photo-data\models\` (not in git). PyTorch and ONNX agree to
9e-7 on 16 real photos. `predict.py PHOTO` prints JSON in the shape of
`contract.json`; `test_predict.py` validates its output against the schema.
Contract note: written against contract v1.0.0; contract v2.0.0 (2026-12-22) merged construction and fallen tree into `obstruction`, renamed `none` to `other`. See CATEGORY.md.
Choices: construction, fallen tree, depth and passability stay
`assessed: false`; **`none` also stays `assessed: false`** because the model
never saw an ordinary street without a problem (its "no" photos are RDD roads
that may be cracked), so it cannot honestly say "all clear".
