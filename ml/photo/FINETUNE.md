# Fine-tuning plan (script written, NOT run)

`finetune_kathmandu.py` has four commands. Nothing here has been trained. It waits for
(1) your reviewed Mapillary export and (2) your phone photos with labels.

## Roles of the data
| Role | Photos | Used for |
|---|---|---|
| train | reviewed Mapillary photos from TRAIN areas (damage + hard negatives) + phone photos from TRAIN blocks | learning |
| val | phone photos from VAL blocks | choosing the confidence cut-off and the checkpoint only |
| test | phone photos from TEST blocks | the MAIN accuracy test, scored once |
| fa | the 300 Mapillary validation photos (held-out areas) | FALSE-ALARM test: false boxes per 100 photos |

Hard negative = the old YOLO drew a box, a person says there is no damage (paving, shutters,
brick, shadows). They are repeated 3 times in `train.txt` (`--hardneg-repeat`).

## Area rules (so the test is honest)
- Same blocks as `mapillary_sample.py` (2 x 2 cells of 0.009 degrees). Checked: the script's
  block function reproduces all 1,500 blocks in `sample.csv`.
- A phone block that already holds Mapillary TRAIN photos can only be train.
- A phone block that holds Mapillary validation photos is test. New blocks go to
  train/val/test by a seeded hash of the block name (about 55/15/30), so adding photos never moves a block.
- `prepare` stops with an error (LEAK) if any block or Mapillary sequence feeds two roles,
  or a val/test phone block holds Mapillary training photos.

## Order
1. `strip`: phone originals (JPG, PNG, HEIC/HEIF) -> 1024 px JPEG copies without GPS + `phone_manifest.csv`
   (block, split, date). `IMG_1.heic` and `IMG_1.jpg` never overwrite each other. HEIC needs `pillow-heif`
   (already installed); if it is missing the command stops instead of skipping the files.
   Label the stripped copies in Label Studio. Originals with GPS stay on D:.
2. `prepare --dry`: prints counts, warnings and leak checks, writes nothing. Then without `--dry`.
3. `train --stage 1` (only after you say go): from `rdd_base` best.pt; the 4-class head is rebuilt for
   2 classes (pothole, crack). `freeze=10` freezes layers 0-9 of the backbone, so the last backbone layer,
   the neck and the head learn; lr 0.002, 40 epochs. Run name `ft_<name>_s1`.
   `train --stage 2`: starts from the stage-1 best.pt and also unfreezes the last two backbone stages
   (`freeze=5`, layers 5-10) at a lower lr 0.0005, 30 epochs. Run name `ft_<name>_s2`. Both runs are kept.
   (The freeze/lr/epoch numbers are starting guesses, not tuned: they are command-line options.)
4. `evaluate`: rdd_base (cracks merged), stage 1 and stage 2 on the same photos.

## What `evaluate` reports
- The cut-off is chosen on phone VAL, then applied to phone TEST (never chosen on test).
- Stage 1 and stage 2 are compared on phone VAL only. The better one (ties: stage 1) is the
  "chosen" model. Phone-test and false-alarm numbers are then written only for rdd_base and the chosen
  model, so the test cannot steer the choice.
- Per-class and overall precision/recall/F1 at IoU 0.5, with a 95% interval from resampling
  whole blocks+dates (photos in one place are not independent).
- False boxes per 100 photos on the Mapillary validation photos.
- Undefined values are `null`, not 0. Warnings are copied into the JSON when the test is small
  (under 3 blocks or 30 boxes).

## Not checked yet
- The Ultralytics head rebuild from 4 to 2 classes is untested here; the first run should print
  "Transferred .../... items".
- Real reviewed exports have not been seen; the parser follows the Label Studio JSON format
  (`annotations[].result`, `was_cancelled`) and is tested on synthetic exports.
- Few reviewed Mapillary photos will contain damage, so the false-alarm set says little about recall.
