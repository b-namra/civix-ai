"""Build ONE zip with what a new maintainer needs from the data folder (CIVIX_PHOTO_DATA).

    python ml/photo/package_handover.py --dry          # list groups, counts, total size; write nothing
    python ml/photo/package_handover.py                # write <data>/handover/civix-photo-handover-<date>.zip
    python ml/photo/package_handover.py verify-rdd-split --lists rdd_split_lists.csv   # after rebuilding RDD2022

IN the zip: Mapillary photos (+ attribution.csv), metadata.csv, sample.csv, cells.jsonl, the Label Studio
files (tasks_claude.json, reviewed_export.json, autosubmit logs, claude labels), the trained YOLO runs
(best.pt, last.pt, results.csv, args.yaml ONLY), the baseline models, phone_manifest.csv if it exists, and
rdd_split_lists.csv (which RDD2022 photo is train/val, so a rebuilt dataset can be checked against it).
OUT of the zip, on purpose: venvs, pip/HF/Torch/Ultralytics caches (he re-downloads CLIP and DINOv2),
the RDD2022 download and its converted copy (rebuilt from the commands in HANDOVER.md), per-epoch
checkpoints, the Label Studio database (it holds users and tokens), original phone photos (GPS), and
anything that looks like a token. A text file that looks like it holds a token or key STOPS the build.

The zip carries MANIFEST.json (path, size, sha256 for every file) and its own sha256 is written beside it.
"""

import argparse
import csv
import datetime
import hashlib
import io
import json
import re
import sys
import zipfile
from pathlib import Path

from common import DATA

TEXT_SUFFIXES = {".csv", ".json", ".jsonl", ".txt", ".yaml", ".yml", ".xml", ".log", ".md"}
STORED_SUFFIXES = {".jpg", ".jpeg", ".png", ".pt", ".onnx"}  # already compressed: store, do not deflate
RUN_FILES = {"best.pt", "last.pt", "results.csv", "args.yaml"}

# What a secret looks like. Only the NAME of the file is ever reported, never the match.
SECRET_PATTERNS = {
    "Mapillary token": re.compile(r"MLY\|\d+\|[A-Za-z0-9]+"),
    "JWT (Label Studio personal token)": re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
    "40-hex token": re.compile(r"(?<![0-9a-fA-F])[0-9a-f]{40}(?![0-9a-fA-F])"),
    "Authorization header": re.compile(r"Authorization\s*[:=]\s*\S+", re.I),
    "api key assignment": re.compile(r"(api[_-]?key|token|secret|password)[\"']?\s*[:=]\s*[\"'][^\"'\s]{12,}", re.I),
}
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def rel(path, root):
    return path.relative_to(root).as_posix()


def collect(root):
    """-> list of (arcname, source Path or None, bytes or None, group). Everything the zip will hold."""
    items = []

    def add(path, group):
        items.append((rel(path, root), path, None, group))

    mly = root / "mapillary"
    if (mly / "images").is_dir():
        for p in sorted((mly / "images").iterdir()):
            if p.is_file():
                add(p, "mapillary photos + attribution.csv")
    for name in ("metadata.csv", "sample.csv", "cells.jsonl", "failed_ids.txt"):
        if (mly / name).is_file():
            add(mly / name, "mapillary tables")
    if (mly / "labelstudio").is_dir():
        for p in sorted((mly / "labelstudio").iterdir()):
            if p.is_file():
                add(p, "label studio files (tasks, export, logs)")
    yolo = root / "runs" / "yolo"
    if yolo.is_dir():
        for run in sorted(p for p in yolo.iterdir() if p.is_dir()):
            for p in sorted(run.glob("**/*")):
                if p.is_file() and p.name in RUN_FILES and p.parent in (run, run / "weights"):
                    add(p, "trained runs (best, last, results, args)")
    runs = root / "runs"
    if runs.is_dir():
        for p in sorted(runs.glob("*.log")):
            add(p, "training logs")
    models = root / "models"
    if models.is_dir():
        for p in sorted(models.iterdir()):
            if p.is_file():
                add(p, "models (baseline classifier, yolo11n start)")
    phone = root / "phone" / "phone_manifest.csv"
    if phone.is_file():
        add(phone, "phone_manifest.csv")
    lists = rdd_split_csv(root)
    if lists:
        items.append(("rdd_split_lists.csv", None, lists, "RDD2022 split list"))
    stats = root / "rdd_yolo" / "stats.json"
    if stats.is_file():
        items.append(("rdd_yolo_stats.json", stats, None, "RDD2022 split list"))
    return items


def rdd_split_csv(root):
    """Which RDD2022 photo is train or val, by file NAME only (no absolute path), from the lists made by
    rdd_to_yolo.py. The split is a seeded hash, so a rebuild gives the same lists; this file proves it."""
    src = root / "rdd_yolo"
    rows = []
    for country in ("India", "Japan", "Czech"):
        for split in ("train", "val"):
            f = src / f"{country}_{split}.txt"
            if f.is_file():
                rows += [(country, split, Path(line.strip()).name) for line in f.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not rows:
        return None
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(["country", "split", "image"])
    w.writerows(sorted(rows))
    return out.getvalue().encode("utf-8")


def sha256_of(path=None, data=None):
    h = hashlib.sha256()
    if data is not None:
        h.update(data)
    else:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
    return h.hexdigest()


def scan_secrets(items):
    """-> (stoppers, emails). stoppers: [(arcname, kind)]; emails: {arcname: count} (reported, not blocking:
    Mapillary creator names and Label Studio exports can hold them)."""
    stop, emails = [], {}
    for arc, path, data, _ in items:
        if Path(arc).suffix.lower() not in TEXT_SUFFIXES:
            continue
        text = data.decode("utf-8", "replace") if data is not None else path.read_text(encoding="utf-8", errors="replace")
        for kind, pattern in SECRET_PATTERNS.items():
            if pattern.search(text):
                stop.append((arc, kind))
        n = len(EMAIL.findall(text))
        if n:
            emails[arc] = n
    return stop, emails


def human(n):
    for unit in ("B", "KiB", "MiB", "GiB"):
        if n < 1024 or unit == "GiB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{n} B"
        n /= 1024


def size_of(item):
    return len(item[2]) if item[2] is not None else item[1].stat().st_size


def summarise(items):
    groups = {}
    for it in items:
        g = groups.setdefault(it[3], [0, 0])
        g[0] += 1
        g[1] += size_of(it)
    return groups


def build(root, out_dir, items):
    out_dir.mkdir(parents=True, exist_ok=True)
    zip_path = out_dir / f"civix-photo-handover-{datetime.date.today():%Y%m%d}.zip"
    manifest = {"created": datetime.datetime.now().isoformat(timespec="seconds"), "files": []}
    with zipfile.ZipFile(zip_path, "w", allowZip64=True) as z:
        for arc, path, data, group in items:
            method = zipfile.ZIP_STORED if Path(arc).suffix.lower() in STORED_SUFFIXES else zipfile.ZIP_DEFLATED
            if data is not None:
                z.writestr(zipfile.ZipInfo(arc, (2026, 1, 1, 0, 0, 0)), data, method)
            else:
                z.write(path, arc, compress_type=method)
            manifest["files"].append({"path": arc, "bytes": size_of((arc, path, data, group)),
                                      "sha256": sha256_of(path, data), "group": group})
        manifest["groups"] = {g: {"files": n, "bytes": b} for g, (n, b) in summarise(items).items()}
        manifest["total_files"] = len(items)
        manifest["total_bytes"] = sum(f["bytes"] for f in manifest["files"])
        z.writestr("MANIFEST.json", json.dumps(manifest, indent=2))
    digest = sha256_of(zip_path)
    (out_dir / (zip_path.name + ".sha256")).write_text(f"{digest}  {zip_path.name}\n", encoding="utf-8")
    return zip_path, digest


def cmd_verify(args):
    """Compare a rebuilt RDD2022 conversion (rdd_to_yolo.py output) against the shipped split list."""
    want = set()
    with open(args.lists, newline="", encoding="utf-8") as f:
        want = {(r["country"], r["split"], r["image"]) for r in csv.DictReader(f)}
    got = set()
    src = DATA / "rdd_yolo"
    for country in ("India", "Japan", "Czech"):
        for split in ("train", "val"):
            f = src / f"{country}_{split}.txt"
            if f.is_file():
                got |= {(country, split, Path(line.strip()).name) for line in f.read_text(encoding="utf-8").splitlines() if line.strip()}
    if want == got:
        print(f"OK: the rebuilt split matches the shipped one ({len(want)} photos)")
        return 0
    print(f"MISMATCH: only in shipped list {len(want - got)}, only in rebuild {len(got - want)}")
    return 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", nargs="?", default="build", choices=["build", "verify-rdd-split"])
    ap.add_argument("--dry", action="store_true", help="list and size everything, write nothing")
    ap.add_argument("--out-dir", default=str(DATA / "handover"))
    ap.add_argument("--lists", default="rdd_split_lists.csv")
    args = ap.parse_args()
    if args.command == "verify-rdd-split":
        sys.exit(cmd_verify(args))
    items = collect(DATA)
    if not items:
        raise SystemExit(f"nothing to package under {DATA}")
    stop, emails = scan_secrets(items)
    print(f"{'group':48}{'files':>8}{'size':>12}")
    for g, (n, b) in summarise(items).items():
        print(f"{g:48}{n:>8}{human(b):>12}")
    total = sum(size_of(i) for i in items)
    print(f"{'TOTAL (uncompressed; photos and weights barely compress)':48}{len(items):>8}{human(total):>12}")
    if emails:
        print("note: e-mail-like text in", ", ".join(f"{a} ({n})" for a, n in emails.items()),
              "- not blocked; check these are creator names or sample text, not yours")
    if stop:
        print("STOP: these files look like they hold a token or key (match not shown):")
        for arc, kind in stop:
            print(f"  {arc}: {kind}")
        raise SystemExit(1)
    print("secret scan: clean")
    if args.dry:
        print("dry run: nothing written")
        return
    zip_path, digest = build(DATA, Path(args.out_dir), items)
    print(f"wrote {zip_path} ({human(zip_path.stat().st_size)})\nsha256 {digest}")


if __name__ == "__main__":
    main()
