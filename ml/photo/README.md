# Civix photo model

Reads one Kathmandu street photo and reports problem types, water depth and
passability. Output shape: [contract.json](contract.json). Data sources:
[DATASETS.md](DATASETS.md).

## This laptop (measured 2026-12-17)

| Item | Found |
|---|---|
| GPU | NVIDIA RTX 4050 Laptop, 6 GB (6141 MiB, 5748 MiB free), driver 617.14 |
| CPU | i7-14700HX. **Windows is using only 4 logical processors** although 20 cores are enabled |
| RAM | 15.7 GB, only 1.6 GB free at the time of the check |
| Disk | C: 23.7 GB free, D: 146 GB free |
| Python | 3.11.9 (default), 3.13 also installed; `uv` available. PyTorch not installed |

## Settings (confirmed by the trial run)

| Setting | Choice | Reason |
|---|---|---|
| Python | 3.11 in its own virtual environment | Already installed and matches the project's `>=3.11` |
| Model | EfficientNet-B0, pretrained on ImageNet | About 5 million parameters: fits 6 GB easily and exports to ONNX |
| Image size | 224 x 224 | The size the pretrained weights were trained on |
| Batch size | 64 | Should fit in 6 GB; drop to 32 if it does not |
| Mixed precision | On | Less graphics memory, faster |
| Data workers | 2 | Few processors and little free RAM |
| Datasets and environment | On D: | C: is too full |

## 5-minute trial (2026-12-18, on mains power)

| Measure | Result |
|---|---|
| Speed | 315 photos per second |
| Graphics memory | 3232 MiB reserved by PyTorch, 3407 MiB used on the card, of 6141 |
| RAM used by training | 3.5 GiB |
| Full training estimate | 32 s per epoch on 3,890 photos, about 8 minutes for 15 epochs |

## Run

```powershell
. .\ml\photo\env.ps1
pip install -r ml\photo\requirements.txt
python ml\photo\download_data.py
python ml\photo\build_manifest.py
python ml\photo\train.py --trial-minutes 5
python ml\photo\train.py --epochs 15
python -m unittest discover -s ml\photo
```

## Why one model with several yes/no outputs

A photo can show water and garbage at once, so each problem gets its own
yes/no score (sigmoid) instead of the classes competing for one answer
(softmax). `none` is derived: it is true when no other problem is detected.
