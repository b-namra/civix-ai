"""Shared pieces of the photo CATEGORY classifier (model 1): what a report photo shows.

Categories (the report types the app knows), plus "other":
    road_damage      pothole, cracks, broken surface
    garbage          litter or a pile of rubbish
    illegal_dumping  bulk waste dumped in a place it should not be (construction debris, sacks)
    waterlogging     standing water on or beside the road
    obstruction anything blocking the way: fallen tree, construction material (gravel, bricks, a barrier), debris
    other            none of the above

A photo can show more than one problem, so the trained model is multi-label (one sigmoid per
category). "other" is not an output: it means no category was detected.

Labels file (CSV, made by you): file, labels, source[, block]
    labels  categories joined with '|' ("garbage|waterlogging"); empty = nothing of the above = other
    source  where the photo came from ("phone", "taco", ...)
Phone photos get their block (street area) from phone_manifest.csv (made by `finetune_kathmandu.py
strip`), joined on `file`. The split rules are the SAME as the road-damage model's, so a street that is
held out for one model is held out for the other.
"""

import csv
import random
from pathlib import Path

CATEGORIES = ["road_damage", "garbage", "illegal_dumping", "waterlogging", "obstruction"]
OTHER = "other"
ALL_LABELS = [*CATEGORIES, OTHER]
MIN_TRAIN_POSITIVES = 10  # a category with fewer training photos is NOT trained: it stays assessed=false
MIN_TEST_POSITIVES = 5  # fewer test photos than this: the score is reported but marked not assessable


def parse_labels(text):
    labels = {t.strip() for t in (text or "").split("|") if t.strip()}
    bad = labels - set(CATEGORIES) - {OTHER}
    if bad:
        raise ValueError(f"unknown category {sorted(bad)}; use {ALL_LABELS}")
    labels.discard(OTHER)
    return labels


def read_rows(labels_csv, manifest_csv=None, images_dir=None):
    """Join labels with the phone manifest (block, split inputs). Returns a list of dict rows with
    file, labels (set), source, block, path. Rows with no block are listed in `problems`."""
    manifest = {}
    if manifest_csv and Path(manifest_csv).exists():
        with open(manifest_csv, newline="", encoding="utf-8") as f:
            manifest = {r["file"]: r for r in csv.DictReader(f)}
    rows, problems = [], []
    with open(labels_csv, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            name = r["file"]
            block = (r.get("block") or manifest.get(name, {}).get("block") or "").strip()
            if not block:
                problems.append(name)
                continue
            rows.append({"file": name, "labels": parse_labels(r.get("labels")),
                         "source": (r.get("source") or "phone").strip(),
                         "block": block, "path": Path(images_dir) / name if images_dir else Path(name)})
    return rows, problems


def assign_splits(rows):
    """train/val/test by BLOCK, the same seeded rule as the road-damage fine-tune (no Mapillary here)."""
    from finetune_kathmandu import phone_split

    for r in rows:
        r["split"] = phone_split(r["block"], set(), set())
    return rows


def check_no_leak(rows):
    """Raise on anything that would make the test look easier than it is.
    - a block (street area) in more than one split
    - when there are several sources: a source in both train and test (the model could learn the
      source's look instead of the problem). With ONE source this cannot hold, so the source-only
      baseline (see category_dino.py) is the guard instead."""
    roles = {}
    for r in rows:
        roles.setdefault(r["block"], set()).add(r["split"])
    shared = sorted(b for b, s in roles.items() if len(s) > 1)
    if shared:
        raise ValueError(f"LEAK: blocks in more than one split: {shared[:5]}")
    sources = {r["source"] for r in rows}
    warnings = []
    if len(sources) > 1:
        train = {r["source"] for r in rows if r["split"] == "train"}
        test = {r["source"] for r in rows if r["split"] == "test"}
        if train & test:
            raise ValueError(f"LEAK: sources in both train and test: {sorted(train & test)}")
    else:
        warnings.append("one source only: the source-only baseline is the guard against learning the source")
    return warnings


# ---------------------------------------------------------------- scoring
def prf(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    return p, r, (2 * p * r / (p + r) if p + r else 0.0)


def per_class(truth, pred, classes=CATEGORIES):
    """truth, pred: lists of sets of category names. -> {class: {tp,fp,fn,precision,recall,f1,positives}}"""
    out = {}
    for c in classes:
        tp = sum(c in t and c in p for t, p in zip(truth, pred))
        fp = sum(c not in t and c in p for t, p in zip(truth, pred))
        fn = sum(c in t and c not in p for t, p in zip(truth, pred))
        pr, rc, f1 = prf(tp, fp, fn)
        out[c] = {"tp": tp, "fp": fp, "fn": fn, "precision": pr, "recall": rc, "f1": f1, "positives": tp + fn}
    return out


def macro_f1(truth, pred, classes):
    """Mean F1 over the given classes only (the ones that have positives and were assessed)."""
    scores = per_class(truth, pred, classes)
    return sum(s["f1"] for s in scores.values()) / len(scores) if scores else 0.0


def assessable(truth, classes=CATEGORIES, minimum=MIN_TEST_POSITIVES):
    return [c for c in classes if sum(c in t for t in truth) >= minimum]


def bootstrap_macro_f1(truth, pred, groups, classes, n=1000, seed=0):
    """95% interval of macro-F1, resampling whole BLOCKS (photos of one street are not independent)."""
    if not classes:
        return None
    rng = random.Random(seed)
    by = {}
    for i, g in enumerate(groups):
        by.setdefault(g, []).append(i)
    keys = list(by)
    vals = []
    for _ in range(n):
        idx = [i for k in (rng.choice(keys) for _ in keys) for i in by[k]]
        vals.append(macro_f1([truth[i] for i in idx], [pred[i] for i in idx], classes))
    vals.sort()
    return vals[int(0.025 * n)], vals[int(0.975 * n) - 1]


def choose_threshold(truth, probs, classes, grid=None):
    """One cut-off for all categories, picked on VAL only (never on test). probs: list of dicts."""
    grid = grid or [i / 20 for i in range(2, 19)]
    best = max(grid, key=lambda t: (macro_f1(truth, [{c for c in classes if p[c] >= t} for p in probs], classes), -abs(t - 0.5)))
    return best


def predict_sets(probs, threshold, classes):
    return [{c for c in classes if p[c] >= threshold} for p in probs]
