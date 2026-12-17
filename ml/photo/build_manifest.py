"""Turn the raw datasets into one manifest with labels, groups and splits.

    python ml/photo/build_manifest.py

A label cell is 1 (yes), 0 (no) or empty (nobody checked). Empty is never "no".
Photos that must not be separated share a group, and a whole group goes to one
split. Kathmandu photos are only ever "test_kathmandu".
"""

import csv
import json
import random
import re
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from common import CACHE, CLASSES, KATHMANDU, MANIFEST, RAW, REVIEW, dhash, open_upright
from PIL import Image

NEAR = 4
SEED = 42
SPLITS = {"train": 0.70, "val": 0.15, "test": 0.15}
YES_NO = {"yes": 1, "no": 0}


def item(source, path, group, origin, **labels):
    return {"source": source, "path": path, "group": group, "origin": origin, "labels": labels}


def rdd_items():
    for path in sorted((RAW / "rdd_india" / "images").glob("*.jpg")):
        label = RAW / "rdd_india" / "labels" / f"{path.stem}.txt"
        if not label.exists():
            continue
        # Neighbouring numbers come from the same drive, so keep blocks together.
        block = int(path.stem.split("_")[-1]) // 100
        damaged = int(bool(label.read_text().strip()))
        yield item("rdd_india", path, f"rdd:{block}", "dataset", road_damage=damaged)


def plitter_items():
    for name in json.loads((RAW / "plitter" / "positives.json").read_text()):
        path = RAW / "plitter" / name
        if path.exists():
            video = re.sub(r"_\d+\.\w+$", "", name)
            yield item("plitter", path, f"plitter:{video}", "dataset", garbage=1)


def roadflood_items():
    base = RAW / "roadflood" / "Dataset"
    for path in sorted((base / "images").glob("*.jpg")):
        mask = base / "labels" / f"{path.stem.replace('image', 'label')}.png"
        if mask.exists() and np.asarray(Image.open(mask)).any():
            yield item("roadflood", path, f"roadflood:{path.stem}", "dataset", waterlogging=1)


def sturm_items():
    for path in sorted((RAW / "sturm" / "upscaled_images").glob("Level*/*.jpg")):
        # Level0 means the car's wheels are clear, not that the road is dry.
        if path.parent.name == "Level0":
            continue
        car = path.stem.split("-Level")[0]
        yield item("sturm", path, f"sturm:{car}", "dataset", waterlogging=1)


def apply_review(items):
    """Add hand-checked labels. A review never overrides a dataset annotation."""
    by_name = {(i["source"], i["path"].name): i for i in items}
    used = 0
    with REVIEW.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            target = by_name.get((row["source"], row["file"]))
            if not target:
                continue
            used += 1
            for name in CLASSES:
                if row.get(name) in YES_NO and name not in target["labels"]:
                    target["labels"][name] = YES_NO[row[name]]
                    target["origin"] = "dataset+review"
    return used


def kathmandu_items():
    labels = KATHMANDU / "labels.csv"
    if not labels.exists():
        return
    with labels.open(newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            found = {n: YES_NO[v] for n in CLASSES if (v := (row.get(n) or "").strip().lower()) in YES_NO}
            path = KATHMANDU / "clean" / row["file"]
            if found and path.exists():
                yield item("kathmandu", path, f"kathmandu:{row.get('place')}", "own", **found)


def prepare(entry):
    """Cache a small copy, so training does not decode large photos every epoch."""
    image = open_upright(entry["path"])
    entry["hash"] = dhash(image)
    cached = CACHE / entry["source"] / f"{entry['path'].stem}.jpg"
    if not cached.exists():
        scale = 256 / min(image.size)
        if scale < 1:
            image = image.resize(
                (round(image.width * scale), round(image.height * scale)), Image.Resampling.BICUBIC
            )
        cached.parent.mkdir(parents=True, exist_ok=True)
        image.save(cached, quality=92)
    entry["cache"] = cached
    return entry


def merge_groups(items):
    """Join groups that share a near-identical photo (union-find)."""
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    hashes = np.array([i["hash"] for i in items], dtype=np.uint64)
    pairs = 0
    for n in range(1, len(items)):
        close = np.flatnonzero(np.bitwise_count(hashes[:n] ^ hashes[n]) <= NEAR)
        for m in close:
            parent[find(items[n]["group"])] = find(items[m]["group"])
        pairs += len(close)
    for entry in items:
        entry["group"] = find(entry["group"])
    return pairs


def assign_splits(items):
    groups = defaultdict(list)
    for entry in items:
        groups[entry["group"]].append(entry)
    by_source = defaultdict(list)
    for name, members in sorted(groups.items()):
        sources = {m["source"] for m in members}
        if "kathmandu" in sources:
            for member in members:
                member["split"] = "test_kathmandu" if member["source"] == "kathmandu" else "dropped"
        else:
            by_source[members[0]["source"]].append(members)
    rng = random.Random(SEED)
    for _, source_groups in sorted(by_source.items()):
        rng.shuffle(source_groups)
        total = sum(len(g) for g in source_groups)
        counts = Counter()
        for members in sorted(source_groups, key=len, reverse=True):
            split = max(SPLITS, key=lambda s: SPLITS[s] * total - counts[s])
            counts[split] += len(members)
            for member in members:
                member["split"] = split


def main():
    items = [*rdd_items(), *plitter_items(), *roadflood_items(), *sturm_items()]
    reviewed = apply_review(items)
    items = [i for i in items if i["labels"]] + list(kathmandu_items())
    with ThreadPoolExecutor(4) as pool:
        items = list(pool.map(prepare, items))
    pairs = merge_groups(items)
    assign_splits(items)

    with MANIFEST.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["path", "source", "group", "split", "origin", *CLASSES])
        for i in items:
            labels = [i["labels"].get(n, "") for n in CLASSES]
            writer.writerow([i["cache"], i["source"], i["group"], i["split"], i["origin"], *labels])

    print(f"{len(items)} photos, {reviewed} hand-checked, {pairs} near-duplicate pairs")
    print("by source:", dict(Counter(i["source"] for i in items)))
    print(f"{'split':16}{'photos':>7}  " + "  ".join(f"{n} yes/no" for n in CLASSES))
    for split in [*SPLITS, "test_kathmandu"]:
        part = [i for i in items if i["split"] == split]
        cells = [
            f"{sum(i['labels'].get(n) == 1 for i in part)}/{sum(i['labels'].get(n) == 0 for i in part)}"
            for n in CLASSES
        ]
        print(f"{split:16}{len(part):>7}  " + "  ".join(f"{c:>{len(n) + 7}}" for c, n in zip(cells, CLASSES)))
    leaked = {i["group"] for i in items if i["split"] == "train"} & {
        i["group"] for i in items if i["split"] in ("val", "test")
    }
    assert not leaked, f"groups in both train and test: {leaked}"


if __name__ == "__main__":
    main()
