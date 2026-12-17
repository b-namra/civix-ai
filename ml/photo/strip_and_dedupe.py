"""Prepare your own Kathmandu photos for labelling.

    python ml/photo/strip_and_dedupe.py

Reads  <data>/kathmandu/inbox/<place>/...   (originals are never changed)
Writes <data>/kathmandu/clean/             no GPS, no EXIF, no original name
       <data>/kathmandu/labels.csv         one row per new photo, for you to fill
       <data>/kathmandu/duplicates.csv     photos that were skipped, and why

The folder name under inbox/ is recorded as the place, so photos of one place
stay on one side of any split. Faces and number plates are NOT blurred.
"""

import argparse
import csv
import hashlib
from pathlib import Path

from common import CLASSES, IMAGE_SUFFIXES, KATHMANDU, dhash, open_upright

LABEL_FIELDS = ["file", "place", *CLASSES, "water_depth", "foot", "motorbike", "car", "bus", "notes"]
NEAR = 4  # fingerprints differing in this many bits or fewer count as the same shot


def register_heic():
    try:
        from pillow_heif import register_heif_opener
    except ImportError:
        return
    register_heif_opener()


def clean_copy(image):
    """A new image holding only the pixels, so no metadata can come along."""
    fresh = image.copy()
    fresh.info.clear()
    return fresh


def read_rows(path):
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def write_rows(path, fields, rows):
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fields)
        writer.writeheader()
        writer.writerows(rows)


def run(root):
    register_heic()
    inbox, clean = root / "inbox", root / "clean"
    inbox.mkdir(parents=True, exist_ok=True)
    clean.mkdir(parents=True, exist_ok=True)
    labels_path = root / "labels.csv"
    rows = read_rows(labels_path)

    seen = {p.name: dhash(open_upright(p)) for p in sorted(clean.glob("*.jpg"))}
    duplicates, added = [], 0
    for source in sorted(inbox.rglob("*")):
        if source.suffix.lower() not in IMAGE_SUFFIXES:
            continue
        relative = source.relative_to(inbox)
        try:
            image = open_upright(source)
        except OSError as error:
            duplicates.append({"file": str(relative), "same_as": "", "reason": f"unreadable: {error}"})
            continue
        name = hashlib.sha256(image.tobytes()).hexdigest()[:16] + ".jpg"
        print_ = dhash(image)
        match = name if name in seen else next(
            (n for n, other in seen.items() if (other ^ print_).bit_count() <= NEAR), None
        )
        if match:
            reason = "identical" if match == name else "near duplicate"
            duplicates.append({"file": str(relative), "same_as": match, "reason": reason})
            continue
        clean_copy(image).save(clean / name, quality=92)
        seen[name] = print_
        place = relative.parts[0] if len(relative.parts) > 1 else ""
        rows.append({"file": name, "place": place})
        added += 1

    write_rows(labels_path, LABEL_FIELDS, rows)
    write_rows(root / "duplicates.csv", ["file", "same_as", "reason"], duplicates)
    missing = sum(not r.get("place") for r in rows)
    print(f"added {added}, skipped {len(duplicates)}, total {len(seen)}")
    if missing:
        print(f"{missing} photos have no place: fill the 'place' column in {labels_path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=KATHMANDU)
    run(parser.parse_args().root)
