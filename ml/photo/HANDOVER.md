# Handover: photo ML (model 1 category, model 2 road damage)

Written 2026-12-23. Everything about the photo models lives in `ml/photo/` on branch `ml/photo-ai`. Do not touch
`app/`, `frontend/`, `citizen-mobile/`, `alembic/`, `scripts/`: other people own them.

**Never commit images, datasets, weights or checkpoints, or any token.** Code and reports only, in small commits.

## 1. One rule about paths

Every script finds its data through **`CIVIX_PHOTO_DATA`** (checked: no script has a drive letter in code;
`common.py` and `predict.py` now stop with a clear message if the variable is unset, instead of defaulting to `D:\`).
Older docs (`BASELINE.md`, `RDD_BASELINE.md`, ...) still say `D:\civix-photo-data`: that was only the author's folder.
Put yours anywhere with about 20 GB free and set the variable once per shell.

## 2. Data folder layout

`<DATA>` = `$CIVIX_PHOTO_DATA`. Unzip the handover zip into it (paths inside the zip are relative to `<DATA>`).

```
<DATA>/
  venv/                    main Python environment            (you create it, section 3)
  labelstudio-venv/        separate environment for Label Studio (section 3)
  labelstudio-data/        Label Studio's own database; NEVER shared (holds users and tokens)
  cache/                   pip, torch, huggingface, ultralytics caches (you create it)
  raw/rdd2022/             RDD2022 zips + extracted/          (rebuilt, section 5)
  rdd_yolo/                converted YOLO lists + yamls        (rebuilt, section 5)
  mapillary/
    images/                1,499 photos + attribution.csv      (in the zip)
    metadata.csv, sample.csv, cells.jsonl, failed_ids.txt     (in the zip)
    labelstudio/           tasks_claude.json, reviewed_export.json, autosubmit_log.{csv,json}, claude_labels.json, ... (in the zip)
  models/                  yolo11n.pt (YOLO start), best.pt + problem_types.onnx/.json (old classifier) (in the zip)
  runs/yolo/rdd_base/      weights/best.pt, last.pt, results.csv, args.yaml  (in the zip; per-epoch files left out)
  runs/*.log               training logs                       (in the zip)
  phone/                   originals/ (GPS, private), images_nogps/, phone_manifest.csv   (you create it, section 7)
  finetune/<name>/         built by `finetune_kathmandu.py prepare`
  category/                features, heads, ONNX from the category classifier
  handover/                where the zip is written
```
In the zip: `rdd_split_lists.csv` and `rdd_yolo_stats.json` sit at the root. Keep them anywhere; section 5 uses them.
`args.yaml` inside the runs holds the author's absolute `D:\` paths. Those lines are history, not settings.

## 3. Environment from scratch

Tested here: **Windows 11, Python 3.11.9**, RTX 4050 laptop GPU (6 GB), driver 617.14, 15.7 GB RAM, 4 logical CPUs.
Other Python 3.11 builds should work; I have not tried 3.12+.

PowerShell:
```
$env:CIVIX_PHOTO_DATA = 'E:\civix-photo-data'          # your folder
New-Item -ItemType Directory -Force $env:CIVIX_PHOTO_DATA | Out-Null
python -m venv "$env:CIVIX_PHOTO_DATA\venv"
. .\ml\photo\env.ps1                                    # sets caches into <DATA>/cache, UTF-8, activates the venv
python -m pip install -r ml/photo/requirements.txt
```
Git Bash equivalent: `export CIVIX_PHOTO_DATA=...; export PYTHONUTF8=1; source $CIVIX_PHOTO_DATA/venv/Scripts/activate`.
Set `TMP`/`TEMP` and `HF_HOME` to folders on your data drive if your system drive is small.

Versions used (from `pip list`): torch 2.16.0+cu132, torchvision 0.29.2+cu132, ultralytics 8.4.247, numpy 2.4.6,
pillow 13.0.0, pillow-heif 1.9.0 (needed for iPhone HEIC), onnx 1.23.2, onnxruntime 1.32.0, transformers 5.27.1,
scikit-learn 1.9.1, opencv-python 5.1.0.95, jsonschema 4.26.0.

**CUDA / GPU notes**
- `requirements.txt` pins `torch==2.16.0+cu132` from the PyTorch CUDA 13.2 index. Without the `+cu132` pin, pip
  installs the CPU-only build and training is very slow. Your NVIDIA driver must be new enough for that CUDA;
  if not, choose the matching index on pytorch.org and change the two torch lines. Check with
  `python -c "import torch;print(torch.cuda.is_available())"`: it must print `True` before you train.
- 6 GB VRAM was enough for YOLO11n at 640 px, batch 16 (and batch 8 for fine-tuning).
- **RAM is the real limit on Windows.** Each dataloader worker costs about 1.9 GB (it loads its own PyTorch+CUDA). The
  author's training crashed four times on 15.7 GB. Use `--workers 1` (the default for fine-tuning); the scripts print
  free RAM each epoch and stop cleanly under 1 GB. Close browsers before long runs.
- `train_rdd.py` keeps Windows awake while it runs: the time limit counts wall-clock time and a sleeping laptop ate a
  10-hour budget once (`runs/yolo/rdd_base_aborted_sleep`, discarded).
- Ultralytics is told to keep its settings under `<DATA>/cache/ultralytics` (`YOLO_CONFIG_DIR`, set by `env.ps1`).

**Label Studio has its own venv** (it needs different pins from the training environment):
```
python -m venv "$env:CIVIX_PHOTO_DATA\labelstudio-venv"
& "$env:CIVIX_PHOTO_DATA\labelstudio-venv\Scripts\python.exe" -m pip install label-studio==1.23.2 "sentry-sdk<3"
```
`sentry-sdk<3` is the pin that was used here (installed: 2.78.0, with Django 5.2.20, label-studio-sdk 2.1.2). If Label Studio
fails to start with a Sentry-related error, check this pin first. Start it with these variables so photos load from disk:
```
$env:LABEL_STUDIO_LOCAL_FILES_SERVING_ENABLED = 'true'
$env:LABEL_STUDIO_LOCAL_FILES_DOCUMENT_ROOT   = "$env:CIVIX_PHOTO_DATA\mapillary"
$env:LABEL_STUDIO_BASE_DATA_DIR               = "$env:CIVIX_PHOTO_DATA\labelstudio-data"
& "$env:CIVIX_PHOTO_DATA\labelstudio-venv\Scripts\label-studio.exe" start --port 8080
```
Your Label Studio is a new, empty install. To reproduce the review project, set a token (below) and run
`labelstudio_setup.py` (it refuses to run twice); the reviewed result is already in `reviewed_export.json`.

**Secrets**: tokens come only from environment variables, are never printed, stored or put in a URL:
`MAPILLARY_TOKEN` (only if you fetch more Mapillary data) and `LABEL_STUDIO_API_KEY`
(enter with `read -r -s -p "key: " LABEL_STUDIO_API_KEY; export LABEL_STUDIO_API_KEY`). The handover zip contains none;
`package_handover.py` stops if it finds something that looks like one.

## 4. Where each model and dataset came from, and the licences

| Item | Source | Licence | Notes |
|---|---|---|---|
| RDD2022 (India, Japan, Czech) | figshare record 21431547 (`rdd2022_download.py`) | **CC BY-SA 4.0** | Share-alike: anything derived from the photos or labels (including trained weights, arguably) carries obligations. Credit the authors. |
| Mapillary photos (1,499) | Mapillary API v4, Kathmandu Valley box | **CC-BY-SA, unverified** | The API has no licence field; terms are *understood* to be CC BY-SA 4.0 but nobody has read the page. `images/attribution.csv` lists creator per photo: credit them. Verify before publishing photos or weights. |
| YOLO11n start weights (`models/yolo11n.pt`) and the `ultralytics` package | Ultralytics | **AGPL-3.0** | Strong copyleft; check what it means if the model is served to users. Ask your supervisor; this is not settled. |
| OpenAI CLIP ViT-B/32 (zero-shot baseline) | `openai/clip-vit-base-patch32` on Hugging Face, 577 MiB | MIT (OpenAI CLIP repo; the HF page shows no licence tag) | You re-download it (not in the zip). |
| DINOv2 ViT-S/14 (category backbone) | `facebook/dinov2-small` on Hugging Face, 84 MiB | Apache-2.0 | You re-download it (not in the zip). |
| Old problem-type classifier | EfficientNet-B0 (torchvision) trained on public sets: STURM, Roadway Flooding, pLitterStreet, RDD India | see `DATASETS.md` per dataset | Baseline only; raw data not in the zip. |
| Label Studio | Heartex | Apache-2.0 | Used as a tool, no code copied. |

**Labels made by an AI.** The Kathmandu Mapillary labels (`claude-pass-1`) were produced by an AI assistant, not a person.
The reviewer chose **not** to audit them: 0 of 336 submitted annotations were opened and corrected, 107 photos were
skipped. They are tagged `ai_unreviewed`; the false-alarm test measures agreement with those labels, not the truth.
See the section at the end of `RDD_BASELINE.md`. Earlier assistant-made labels in `labels/assistant_review.csv` also
still need a human sample check.

## 5. Rebuild RDD2022 (not in the zip) and check the split matches

Download 3 country zips (India 502 MiB, Japan 1.0 GiB, Czech 245 MiB; about 1.7 GiB; read out of figshare's 13 GB
file with range requests; re-running skips what is done), then convert:
```
python ml/photo/rdd2022_download.py
python ml/photo/rdd_to_yolo.py
python ml/photo/package_handover.py verify-rdd-split --lists rdd_split_lists.csv
```
The validation split is deterministic (blocks of 50 consecutive photo numbers, hashed with seed `civix-rdd-1`, 15%
validation), so your rebuild gives the same lists. The last command compares your lists with the author's by file name
and prints `OK` or `MISMATCH`. Expected counts are in `rdd_yolo_stats.json` (India: 6,312 train / 1,394 val photos,
1,221 validation boxes). Do not train until it says OK: scores are comparable only on the same split.
The `.yaml` and `*_train.txt` files hold absolute paths, so they must be rebuilt on your machine, not copied.

## 6. What is trained so far

| Model | Data | Result | Where |
|---|---|---|---|
| Problem types, EfficientNet-B0, 15 epochs | public sets | test F1: waterlogging 0.997, road damage 0.695, garbage 0.990. **Public data only; says nothing about Kathmandu.** Waterlogging cannot be tested for a source shortcut. | `BASELINE.md`, `results/baseline_metrics_test.json` |
| Road damage `rdd_base`, YOLO11n, 19 epochs, 640 px | RDD India+Japan+Czech train blocks (17,705 photos) | India validation (1,394 photos, 1,221 boxes): **F1 0.30 at conf 0.25** (P 0.72, R 0.24), 0.34 at best cut-off 0.16 (picked on the same split, optimistic), mAP50 0.317. Potholes F1 0.45, alligator crack 0.55, thin cracks weak, transverse crack unreliable (20 val boxes). Still improving at epoch 19. | `RDD_BASELINE.md`, `results/rdd_base_metrics.json`, `runs/yolo/rdd_base` |
| Category classifier (CLIP zero-shot; DINOv2 head) | none | **Not scored, not trained.** Code and tests only. | `CATEGORY.md`, `category_*.py` |
| Fine-tune on Kathmandu | - | **Not trained.** Waiting for phone photos. | `FINETUNE.md` |

Mapillary data: 197,624 photos listed, 1,500 sampled (1,200 train / 300 validation, split by 2x2-cell blocks), 1,499
downloaded. The RDD model was run on them as pre-labels; the AI first-pass boxes are 27 train + 8 validation, 214 val
and 87 train photos marked "no damage". The 300 validation photos are now a **false-alarm test**, not an accuracy test.
Contract: `contract.json` v2.0.0 (categories road_damage, garbage, illegal_dumping, waterlogging, obstruction, other).

## 7. Next steps, in order

Details and the reasons for each rule: `PHONE_PHOTOS.md`, `FINETUNE.md`, `CATEGORY.md`.

1. **Phone photos** (`PHONE_PHOTOS.md`): landscape, 2-6 m, GPS on, 300-500 photos across at least 10 street blocks,
   about half with no damage. Put originals in `<DATA>/phone/originals/` (private: they carry GPS; never share or commit).
2. **Strip** to GPS-free 1024 px JPEGs plus `phone_manifest.csv` (handles JPG, PNG, HEIC):
   `python ml/photo/finetune_kathmandu.py strip`
3. **Label** the stripped photos (boxes: pothole, crack; and the category CSV `file,labels,source`). Nothing of this is
   labelled yet.
4. **Prepare** (area-safe split, leak check, hard negatives x3): `... finetune_kathmandu.py prepare --name km1 --mapillary-export <DATA>/mapillary/labelstudio/reviewed_export.json --phone-export <labelled export> --dry`
   then without `--dry`. It refuses to run without phone validation photos, and prints warnings about AI labels.
5. **Train stage 1** (head, backbone frozen) then **stage 2** (last backbone stages, lower learning rate):
   `... finetune_kathmandu.py train --name km1 --stage 1` and `--stage 2`. The 4-class to 2-class head rebuild is
   **untested**: the first stage-1 log must print `Transferred ... items`; check it.
6. **Evaluate**: `... finetune_kathmandu.py evaluate --name km1`. The stage is chosen on phone val only; test and the
   false-alarm number are written once, for the original model and the chosen one. Report RDD-only vs fine-tuned F1
   on held-out Kathmandu streets, with the confidence interval.
7. **Category classifier**: `category_zeroshot.py eval`, then `category_dino.py train`. It refuses to export if its
   source-only baseline matches it.
8. **ONNX export**: `category_dino.py export --name <n>` (category) and `export_onnx.py` (old classifier).
   `predict.py` reads them into `contract.json` v2. Duet owns the backend side.

Still open: verify the Mapillary licence; settle the AGPL question; human spot-check of AI labels; the 4-to-2 head
transfer; the YOLO box detector has no way yet to feed the category contract.

## 8. Tests

Focused, each with a timeout, with `CIVIX_PHOTO_DATA` set:
`timeout 300 python -m unittest test_finetune_kathmandu test_labelstudio_setup test_labelstudio_autosubmit test_category test_predict test_package_handover`
(from `ml/photo/`). `pytest` is not installed or needed.

## 9. This zip

Built by `package_handover.py` (`--dry` first). It lists every file with size and sha256 in `MANIFEST.json`; the zip's own
sha256 is in the `.sha256` file beside it. Check it after copying: `certutil -hashfile <zip> SHA256`.
Left out on purpose: both venvs, all caches, the RDD2022 download and conversion, per-epoch checkpoints, the Label Studio
database, original phone photos, anything token-like.
