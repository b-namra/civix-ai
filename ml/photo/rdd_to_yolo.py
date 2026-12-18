"""Unzip the RDD2022 country zips and convert the labels to YOLO format.

    python ml/photo/rdd_to_yolo.py

RDD2022 ships only the training part with labels (the test part has none), so
we cut our own validation split from it. Neighbouring photo numbers are
frames from the same drive, so the split is by blocks of 50 consecutive
numbers: a block is wholly train or wholly validation (seeded, about 15%
validation). A random photo-by-photo split would leak near-identical frames.

Keeps the four standard classes. Other label types some countries carry
(for example crosswalk or white-line blur) are dropped and counted.
Photos with no kept box stay in as empty-label photos (background).
"""

import hashlib
import json
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from common import DATA

SRC = DATA / "raw" / "rdd2022"
OUT = DATA / "rdd_yolo"
COUNTRIES = ["India", "Japan", "Czech"]
CLASSES = ["D00", "D10", "D20", "D40"]  # longitudinal, transverse, alligator crack, pothole
NAMES = ["longitudinal_crack", "transverse_crack", "alligator_crack", "pothole"]
BLOCK = 50
VAL_SHARE = 0.15
SEED = "civix-rdd-1"


def is_val(country, name):
    number = int(re.search(r"(\d+)\.\w+$", name).group(1))
    key = f"{SEED}:{country}:{number // BLOCK}".encode()
    return int(hashlib.sha1(key).hexdigest(), 16) % 1000 < VAL_SHARE * 1000


def convert_xml(path):
    root = ET.parse(path).getroot()
    width, height = int(root.findtext("size/width")), int(root.findtext("size/height"))
    lines, dropped = [], 0
    for obj in root.iter("object"):
        label = (obj.findtext("name") or "").strip()
        if label not in CLASSES:
            dropped += 1
            continue
        box = obj.find("bndbox")
        x1, y1, x2, y2 = (float(box.findtext(k)) for k in ("xmin", "ymin", "xmax", "ymax"))
        x1, x2 = max(0.0, min(x1, width)), max(0.0, min(x2, width))
        y1, y2 = max(0.0, min(y1, height)), max(0.0, min(y2, height))
        if x2 - x1 < 2 or y2 - y1 < 2:
            dropped += 1
            continue
        lines.append(f"{CLASSES.index(label)} {(x1 + x2) / 2 / width:.6f} {(y1 + y2) / 2 / height:.6f} "
                     f"{(x2 - x1) / width:.6f} {(y2 - y1) / height:.6f}")
    return lines, dropped


def main():
    stats, lists = {}, {}
    OUT.mkdir(parents=True, exist_ok=True)
    for country in COUNTRIES:
        folder = SRC / "extracted"
        if not (folder / country / "train" / "images").exists():
            print(f"unzipping {country}", flush=True)
            with zipfile.ZipFile(SRC / f"{country}.zip") as z:
                z.extractall(folder)
        base = folder / country / "train"
        labels = base / "labels"
        labels.mkdir(exist_ok=True)
        counts = {"train": 0, "val": 0, "boxes_train": 0, "boxes_val": 0, "background": 0, "dropped_boxes": 0,
                  "no_xml": 0, "per_class_val": [0] * 4, "per_class_train": [0] * 4}
        for image in sorted((base / "images").glob("*.jpg")):
            xml = base / "annotations" / "xmls" / (image.stem + ".xml")
            lines, dropped = convert_xml(xml) if xml.exists() else ([], 0)
            counts["no_xml"] += not xml.exists()
            counts["dropped_boxes"] += dropped
            (labels / (image.stem + ".txt")).write_text("\n".join(lines), encoding="utf-8")
            split = "val" if is_val(country, image.name) else "train"
            lists.setdefault((country, split), []).append(str(image))
            counts[split] += 1
            counts[f"boxes_{split}"] += len(lines)
            counts["background"] += not lines
            for line in lines:
                counts[f"per_class_{split}"][int(line.split()[0])] += 1
        stats[country] = counts
    for (country, split), paths in lists.items():
        (OUT / f"{country}_{split}.txt").write_text("\n".join(paths), encoding="utf-8")
    names = "\n".join(f"  {i}: {n}" for i, n in enumerate(NAMES))
    train = [f"  - {OUT / f'{c}_train.txt'}" for c in COUNTRIES]
    yamls = {
        # Train on all three countries; judge on each country's own validation blocks.
        "rdd_all.yaml": (train, [f"  - {OUT / f'{c}_val.txt'}" for c in COUNTRIES]),
        "rdd_india_val.yaml": (train, [f"  - {OUT / 'India_val.txt'}"]),
        "rdd_india_only.yaml": ([f"  - {OUT / 'India_train.txt'}"], [f"  - {OUT / 'India_val.txt'}"]),
    }
    for name, (tr, va) in yamls.items():
        (OUT / name).write_text(f"path: {OUT}\ntrain:\n" + "\n".join(tr) + "\nval:\n" + "\n".join(va)
                                + f"\nnames:\n{names}\n", encoding="utf-8")
    (OUT / "stats.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")
    print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    main()
