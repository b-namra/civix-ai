# Photo category classifier (model 1)

What a report photo shows: road_damage, garbage, illegal_dumping, waterlogging, obstruction, or other
(no category detected). One photo can show several. Separate from the road-damage detector (model 2).

## Status (2026-12-22)
- Zero-shot CLIP baseline: code written, runs. **No score yet**: it needs labelled photos (yours) or a public set.
- DINOv2 head pipeline and ONNX export: code written, tested on synthetic data. **Not trained** on anything real.
- No Kathmandu photo has been used for anything here. The three real street photos I ran through CLIP to check
  it runs were unlabelled; two of them came out "obstruction" at 0.78 and 0.92, which hints that the zero-shot
  prompts over-call obstruction on ordinary streets. That is an anecdote, not a measurement.

## Downloads (all approved, all on D:, none in git)
| What | Size |
|---|---|
| openai/clip-vit-base-patch32 weights | 577 MiB |
| facebook/dinov2-small (ViT-S/14) weights | 84 MiB |
| `transformers` package and its small dependencies | about 40 MiB (not measured) |
HF cache: `D:\civix-photo-data\cache\hf` (set `HF_HOME`). Run with `HF_HUB_OFFLINE=1` to be sure nothing downloads.

## Public set for zero-shot
None downloaded. I did not find a verified small one (TACO's size I have not checked), so the zero-shot
score waits for your photos.

## Commands
Labels CSV: `file,labels,source[,block]` (labels joined with `|`, empty = other). Phone photos get their block from
`phone_manifest.csv`.
```
python ml/photo/category_zeroshot.py predict --image photo.jpg
python ml/photo/category_zeroshot.py eval --labels labels.csv --images <dir> --out ml/photo/results/category_zeroshot.json
python ml/photo/category_dino.py train --labels labels.csv --images <dir> --name v1     # only when you say go
python ml/photo/category_dino.py export --name v1
```

## Rules built in
- Split by block (street area) with the same seeded rule as the damage model. Shared block = LEAK, stops.
- With several sources, a source in both train and test = LEAK, stops.
- A category with < 10 training photos is not trained: `assessed=false`, output 0.
- Categories with < 5 test photos are not scored.
- Cut-off chosen on val only; test scored once; 95% interval resamples blocks.
- **Source-only baseline**: same pipeline on file facts only (source, size, file size, mean colour). If the model's
  lower 95% bound is not above it, `export` refuses. (On the synthetic test data, where class = colour, the baseline
  matched the model and the check correctly said invalid.)

## ONNX
`photo_category.onnx`: input `photo` (N,3,224,224, ImageNet-normalised), output `probabilities` (N,5) in this order:
road_damage, garbage, illegal_dumping, waterlogging, obstruction (0-1, already sigmoid). Sidecar
`photo_category.json` has classes, `assessed`, threshold, mean/std, model_version: the same pair layout as
`problem_types.onnx/.json`. Checked with the real DINOv2-small: 84.4 MiB, PyTorch vs ONNX gap 7e-7 (random head).
`contract.json` is now **v2.0.0** with exactly these categories in this order: road_damage, garbage, illegal_dumping,
waterlogging, obstruction (fallen trees and construction material), other. `other` is derived (nothing detected) and is
assessed only when all five are assessed; its confidence is 1 minus the highest of the five. `predict.py` writes v2 and
loads `photo_category.onnx/.json` by default. The backend side (Duet) is separate and not touched here.
The old v1 baseline model (`problem_types.*`) still loads with `--model-name problem_types`: its waterlogging,
road_damage and garbage map across; its construction/fallen_tree outputs were never trained and are dropped.

## Limits
Test photos from one phone and one city; "other" is only "nothing detected", so it is as good as the thresholds;
garbage vs illegal_dumping differ by degree and will be confused.
