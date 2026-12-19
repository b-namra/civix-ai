# Mapillary sample and Label Studio

Photos come from Mapillary (street-level photos shared by volunteers) inside the
Kathmandu Valley box (west 85.20, south 27.60, east 85.55, north 27.82).

## Licence and attribution

The Mapillary API has **no licence field**. Mapillary's terms are understood to be
CC BY-SA 4.0, but I could not read that page automatically, so every record says
**"CC-BY-SA-4.0 (unverified)"**. Verify it before publishing any photo or trained weights.
`images/attribution.csv` (next to the photos, on D:) lists image id, creator, capture date,
licence, sequence, place and split for every photo. Credit the creators in the project report.

## The sample (seed 7, `mapillary_sample.py`)

197,624 photos listed -> 197,393 usable (year 1970 and panoramas dropped) -> **1,500 chosen**.

| Rule | Result |
|---|---|
| At most 5 per sequence, >= 50 m apart | 796 sequences |
| At most 10 per 0.009-degree cell | 355 cells, max 10, median 4 |
| No creator over 10% | 88 creators, largest exactly 10.0% |
| About 70% from 2019 | 70% |
| Some June-September | **56%** (asked for at least 20%). The valley's photos themselves are 55% June-September (71% among 2019 or later), so a random sample is monsoon-heavy |
| Split by area | 148 blocks of 2 x 2 whole cells; **1,200 train / 300 validation**; no block and no sequence is in both |

Per year: 2014: 1, 2015: 176, 2016: 11, 2017: 246, 2018: 16, 2019: 114, 2020: 20, 2021: 13,
**2022: 662**, 2023: 42, 2024: 68, 2025: 88, 2026: 43.
Note: 44% of the sample is from 2022 (one big collection period), so the model will learn 2022
camera styles best. The rules asked for were met; to broaden it, cap photos per year.

## Label Studio (local, nothing leaves the laptop)

Use a separate environment on D: so it cannot disturb the training one:

```bash
python -m venv /d/civix-photo-data/labelstudio-venv
source /d/civix-photo-data/labelstudio-venv/Scripts/activate
pip install label-studio

export LABEL_STUDIO_LOCAL_FILES_SERVING_ENABLED=true
export LABEL_STUDIO_LOCAL_FILES_DOCUMENT_ROOT='D:\civix-photo-data\mapillary'
export LABEL_STUDIO_BASE_DATA_DIR='D:\civix-photo-data\labelstudio-data'
label-studio start
```

1. Create a project; under Labeling Setup choose Custom template and paste `labelstudio/config.xml` (two labels: pothole, crack).
2. Settings, Cloud Storage, Add Source Storage, **Local files**: absolute path `D:\civix-photo-data\mapillary\images`, import method "Files". Sync is not needed; the tasks file points to the same folder.
3. Import `labelstudio/tasks.json`. Each photo shows the model's boxes as editable pre-annotations; accept, fix or delete them, add missed ones, and press Submit. A photo with nothing to label must still be submitted (empty = "no damage").
4. Export as JSON (not "YOLO") and tell me when done.

Label rules: `pothole` = a hole in the road surface. `crack` = any crack, long, cross or
alligator (the model's three crack types are merged on purpose). Do not label road
markings, manholes or shadows. Photos from before 2019 are lower quality; label what you can see.

## Fast path: build the review project with a script
`ml/photo/labelstudio_setup.py` creates the project "kathmandu-review", adds the images folder,
imports `tasks_claude.json` (YOLO + `claude-pass-1` predictions), switches the pre-labels on and
creates two saved tabs ("1 - validation (300)", "2 - train with Claude labels (143)").
It reads the key from `LABEL_STUDIO_API_KEY`, never prints or saves it, and refuses to run twice.
The manual steps above are only needed if the script cannot be used.
