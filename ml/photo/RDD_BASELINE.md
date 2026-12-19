# RDD2022 road-damage baseline (YOLO11n, 2026-12-19)

**This is an under-trained baseline, not a finished model.** Use the numbers to
see the pipeline works and where it is weak, not as the accuracy we will end with.

## What was trained

| Item | Value |
|---|---|
| Data | RDD2022 India + Japan + Czech train blocks: 17,705 photos ([DATASETS.md](DATASETS.md)) |
| Model | YOLO11n pretrained on COCO, 640 px, mixed precision, batch 16, 2 data workers |
| Judged on | **RDD India validation split**: 1,394 photos, 1,221 boxes (blocks of consecutive photos, never in training) |
| Epochs finished | **10** of a planned 19 (best checkpoint = epoch 10, chosen by Ultralytics' own fitness on this same split) |
| Checkpoints | every epoch, on D: (`runs/yolo/rdd_base/weights`), not in git |
| Raw numbers | [results/rdd_base_metrics.json](results/rdd_base_metrics.json) |

## Scores on India validation

A detection counts as right when its box overlaps a real box by IoU >= 0.5 and the class
matches. "Overall" is the plain average of the four class values.

| Class | Boxes in val | P @0.25 | R @0.25 | **F1 @0.25** | F1 at best cut-off (0.09) | mAP50 |
|---|---|---|---|---|---|---|
| longitudinal crack | 274 | 0.85 | 0.01 | 0.03 | 0.20 | 0.15 |
| transverse crack | **20** | n/a | 0.00 | 0.00 | 0.00 | 0.06 |
| alligator crack | 344 | 0.72 | 0.38 | **0.50** | 0.47 | 0.50 |
| pothole | 583 | 0.57 | 0.20 | **0.30** | 0.34 | 0.30 |
| **overall (macro)** | 1,221 | 0.79 | 0.15 | **0.21** | **0.25** | mAP50 0.25, mAP50-95 0.11 |

- "@0.25" = only boxes the model is at least 25% sure of. It is a fixed, untuned
  cut-off. "Best cut-off" was picked by looking at this same split, so it is optimistic.
- Transverse crack has only 20 validation boxes and 48 training boxes in India
  (Japan adds 3,390): its number is noise. Precision shows 1.0 because the model
  made no confident predictions at all; read it as "no result".
- The model is cautious: precision is decent, recall is low. Cracks, the thin
  long shapes, are the weakest; alligator cracks and potholes (large areas) are better.
- Only the India validation split was used to choose the checkpoint and to report. There is no
  separate held-out test (RDD's own test labels are not published), so the true
  score is probably a little lower.

## What went wrong (so the numbers are read fairly)

1. **Sleep ate the first run.** The time limit counts real time; the laptop slept
   ~10 hours and the run stopped after 2 epochs. Fix: `train_rdd.py` now keeps Windows awake
   while it runs (only while it runs; no system setting was changed). That run was discarded.
2. **Out of memory, 4 crashes.** Free RAM was 0.6-2.4 GB of 15.7 GB (other programs
   hold most of it) and a data worker failed to allocate memory. Each crash was
   resumed from the last epoch checkpoint. Side effect: every resume restarts the
   time budget, so the 2.5 h cap did not hold overall.
3. **Swapping slowed epochs from ~6 min to ~20 min,** so I stopped at epoch 10 instead
   of the planned 19. The learning rate had not decayed to its end and the final
   "no mosaic" epochs never ran. The cause is the machine's RAM, not the model: with
   closed browsers and WSL shut down, the remaining 9 epochs would take roughly an hour.

To finish the schedule: `python ml/photo/train_rdd.py --name rdd_base --resume`
(then `python ml/photo/evaluate_rdd.py --run rdd_base`).

## Why this matters for the next steps

This number should rise with a full schedule, but I have not measured by how much, so do not
quote a target. Also, India's labels are thin: 4,483 of 7,706 India photos (58%) have no
kept damage box, and nobody checked that they are clean, so some misses may be missing labels.
