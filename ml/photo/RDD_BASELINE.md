# RDD2022 road-damage baseline (YOLO11n, finished 2026-12-19)

A **baseline** for model 2: the first honest number, trained on public data only.
It has not seen a single Kathmandu street.

## What was trained

| Item | Value |
|---|---|
| Data | RDD2022 India + Japan + Czech train blocks: 17,705 photos ([DATASETS.md](DATASETS.md)) |
| Model | YOLO11n pretrained on COCO, 640 px, mixed precision, batch 16 |
| Schedule | **All 19 epochs**, stopped by epoch count (not by time) |
| Judged on | **RDD India validation split**: 1,394 photos, 1,221 boxes, cut in blocks of consecutive photos so no neighbouring frame was trained on |
| Checkpoint | best by Ultralytics' own fitness, which was the last epoch (19) |
| Raw numbers | [results/rdd_base_metrics.json](results/rdd_base_metrics.json) (final), [results/rdd_base_epoch10_metrics.json](results/rdd_base_epoch10_metrics.json) (earlier, under-trained) |
| Weights | on D: only, not in git |

## Scores on India validation (final)

A detection is right when its box overlaps a real box by IoU >= 0.5 and has the right class.
"Overall" is the plain average of the four classes.

| Class | Boxes in val | P @0.25 | R @0.25 | **F1 @0.25** | F1 at best cut-off (0.16) | mAP50 |
|---|---|---|---|---|---|---|
| longitudinal crack | 274 | 0.60 | 0.11 | 0.18 | 0.28 | 0.24 |
| transverse crack | **20** | n/a | 0.00 | 0.00 | 0.09 | 0.06 |
| alligator crack | 344 | 0.64 | 0.49 | **0.55** | 0.55 | 0.56 |
| pothole | 583 | 0.63 | 0.35 | **0.45** | 0.44 | 0.42 |
| **overall (average)** | 1,221 | 0.72 | 0.24 | **0.30** | **0.34** | mAP50 0.32, mAP50-95 0.14 |

Compared with the earlier stopped-at-epoch-10 run: overall F1 at 0.25 went 0.21 -> 0.30 and mAP50 0.25 -> 0.32.

How to read it:
- "@0.25" keeps only boxes the model is at least 25% sure of: a fixed cut-off chosen
  before looking. "Best cut-off" was picked on this same split, so it is optimistic.
- The model is cautious: when it draws a box it is usually right (precision 0.72), but
  it finds only about a quarter of the damage (recall 0.24).
- Large shapes work best (alligator cracks, potholes). Thin long cracks are weak.
- Transverse crack has 20 validation boxes and 48 India training boxes: its number is
  noise (precision "1.0" at 0.25 just means it made no confident predictions).
- The checkpoint and the table use the same split, and RDD's own test labels are not
  published, so the real score is probably a little lower. It was still rising when the
  schedule ended (mAP50 0.305, 0.313, 0.317 over the last three epochs), so more epochs would
  probably help; I have not measured how much.
- India's labels are thin: 4,483 of 7,706 India photos (58%) have no kept damage box and
  nobody checked they are clean, so some "misses" may be unlabelled damage.

## What went wrong on the way (so the numbers are read fairly)

1. **Sleep ate the first run.** The time limit counts real time; the laptop slept ~10 hours
   and that run stopped after 2 epochs. Discarded. `train_rdd.py` now keeps Windows awake while
   it runs (nothing is changed on the system).
2. **RAM.** This laptop has 15.7 GB, and other programs use about 10 GB. Training on Windows
   used 9.7 GB with 2 data workers (main process 5.9 GB + 1.9 GB per worker, each worker loads
   its own PyTorch and CUDA). That caused 4 crashes, then 20-minute epochs from swapping.
3. **Fixes:** the script prints free RAM each epoch and stops cleanly if it falls under 1 GB,
   and the last 3 epochs ran with 1 data worker (free RAM stayed about 2 GB, 3 minutes per
   epoch). The run was resumed from per-epoch checkpoints several times (epochs 1-10, 11-12,
   13-14, 15-16, 17-19). Each resume restores the optimizer state, so this should match one
   continuous run closely, but it is not bit-identical.
4. After a clean stop Ultralytics marks the run finished and strips `last.pt`; the script
   now restores the newest full per-epoch checkpoint on resume.

Resume or re-run: `python ml/photo/train_rdd.py --name rdd_base --resume --epochs-cap 19 --workers 1`,
score with `python ml/photo/evaluate_rdd.py --run rdd_base`.

## Mapillary labels: AI-generated, NOT audited (2026-12-22)

All Kathmandu Mapillary labels used for fine-tuning and for the false-alarm test were made by an AI
(`claude-pass-1`, an assistant looking at the photos), not by a person. The reviewer chose to skip the audit.
In the export of 2026-12-22 no AI annotation was opened and updated by a person (0 of 336 submitted,
0 corrected), so none of them counts as human-checked.

- Train: 114 photos (27 with boxes: 15 pothole, 17 crack), all `ai_unreviewed`.
- False-alarm set: 222 photos (8 with boxes), all `ai_unreviewed`.
- 107 photos the AI skipped are excluded.

What this means: the false-alarm number measures agreement with the AI's labels, not with the truth, and
training on these labels can copy the AI's mistakes. Only the phone-photo test (labelled by a person) is a
human-checked result. Report any Mapillary-based number with this caveat.
