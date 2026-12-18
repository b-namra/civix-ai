"""List Mapillary photos of the Kathmandu Valley (metadata only, NO image download).

    set MAPILLARY_TOKEN=...   (PowerShell:  $env:MAPILLARY_TOKEN = "MLY|...")
    python ml/photo/mapillary_fetch.py

Writes <data>/mapillary/metadata.csv and prints counts. Downloading images is a
separate step that is only written after the counts have been approved.

How it works, from the Mapillary API documentation (read 2026-12-18):
- A bbox search must cover less than 0.01 square degrees; we use cells under 0.009 degrees a side.
- If a cell holds more photos than `limit`, the API silently returns only the ones
  nearest the cell centre. So a cell that comes back full is split in four and
  searched again, down to a minimum size, and any still-full cell is reported.
- Search is limited to 10,000 requests a minute; we stay far below that.
- The token is read from the environment, sent in a header (never in a URL), and never printed or saved.
- Each finished cell is cached, so an interrupted run resumes.
"""

import argparse
import csv
import json
import math
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timezone

from common import DATA

WEST, SOUTH, EAST, NORTH = 85.20, 27.60, 85.55, 27.82
MAX_CELL = 0.009  # degrees, per side
MIN_CELL = 0.0005  # about 50 m: below this a full cell is only reported
LIMIT = 2000
PAUSE = 0.15  # seconds between requests (about 400 a minute; the cap is 10,000)
FIELDS = "id,captured_at,geometry,sequence,creator,is_pano"
API = "https://graph.mapillary.com/images"
OUT = DATA / "mapillary"
# The API has no licence field. Mapillary's terms say CC BY-SA 4.0, but that page
# could not be read automatically, so the value says it is unverified.
LICENSE = "CC-BY-SA-4.0 (per Mapillary terms; not in API; unverified)"
COLUMNS = ["id", "lat", "lon", "captured_at", "sequence_id", "creator", "creator_id", "is_pano", "license"]


def tile(west=WEST, south=SOUTH, east=EAST, north=NORTH, max_cell=MAX_CELL):
    """Equal cells covering the box, each strictly smaller than max_cell on both sides."""
    cols = math.floor((east - west) / max_cell) + 1
    rows = math.floor((north - south) / max_cell) + 1
    dx, dy = (east - west) / cols, (north - south) / rows
    return [(west + c * dx, south + r * dy, west + (c + 1) * dx, south + (r + 1) * dy)
            for r in range(rows) for c in range(cols)]


class Fetcher:
    def __init__(self, token):
        self._token = token  # never printed, never written

    def search(self, box, include_pano=False):
        query = {"bbox": ",".join(f"{v:.6f}" for v in box), "fields": FIELDS, "limit": LIMIT}
        if not include_pano:
            query["is_pano"] = "false"
        request = urllib.request.Request(API + "?" + urllib.parse.urlencode(query),
                                         headers={"Authorization": f"OAuth {self._token}"})
        for attempt in range(8):
            time.sleep(PAUSE)
            try:
                with urllib.request.urlopen(request, timeout=60) as r:
                    return json.load(r)["data"]
            except urllib.error.HTTPError as error:
                body = error.read().decode("utf-8", "replace")[:300].replace(self._token, "<token>")
                if error.code in (401, 403) and "limit" not in body.lower():
                    sys.exit(f"Mapillary refused the token (HTTP {error.code}). Check MAPILLARY_TOKEN.")
                if '"code":100' in body.replace(" ", ""):
                    raise TooDense(body) from None
                time.sleep(min(2**attempt * 2, 120))  # rate limit or transient error: back off
            except (OSError, ValueError):
                time.sleep(min(2**attempt, 60))
        sys.exit("Mapillary kept failing; try again later.")


class TooDense(Exception):
    """The API gave up searching this cell: split it."""


def split(box):
    w, s, e, n = box
    mx, my = (w + e) / 2, (s + n) / 2
    return [(w, s, mx, my), (mx, s, e, my), (w, my, mx, n), (mx, my, e, n)]


def collect(fetch, box, report):
    """All photos in the box, splitting any cell the API could not return whole."""
    try:
        found = fetch(box)
    except TooDense:
        found = None
    if found is not None and len(found) < LIMIT:
        return found
    if (box[2] - box[0]) / 2 < MIN_CELL:
        report["still_full"].append(box)
        return found or []
    report["splits"] += 1
    return [p for part in split(box) for p in collect(fetch, part, report)]


def to_row(p):
    lon, lat = p["geometry"]["coordinates"]
    taken = datetime.fromtimestamp(p["captured_at"] / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    creator = p.get("creator") or {}
    return {"id": p["id"], "lat": round(lat, 7), "lon": round(lon, 7), "captured_at": taken,
            "sequence_id": p.get("sequence", ""), "creator": creator.get("username", ""),
            "creator_id": creator.get("id", ""), "is_pano": p.get("is_pano", False), "license": LICENSE}


def summarise(rows):
    seq, creators = Counter(r["sequence_id"] for r in rows), Counter(r["creator"] for r in rows)
    years = Counter(r["captured_at"][:4] for r in rows)
    print(f"photos: {len(rows)}")
    print(f"sequences: {len(seq)} (largest {max(seq.values(), default=0)} photos)")
    print(f"creators: {len(creators)}; the top 5 hold {sum(c for _, c in creators.most_common(5))} photos")
    print("by year:", dict(sorted(years.items())))
    print(f"if at most 5 per sequence: {sum(min(5, c) for c in seq.values())} photos available")
    cells = Counter((round(float(r['lat']) / 0.009), round(float(r['lon']) / 0.009)) for r in rows)
    print(f"areas (0.009-degree cells) with photos: {len(cells)}; the busiest holds {max(cells.values(), default=0)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--include-pano", action="store_true", help="also list 360-degree photos (skipped by default)")
    args = parser.parse_args()
    token = os.environ.get("MAPILLARY_TOKEN", "").strip()
    if not token:
        sys.exit(
            "MAPILLARY_TOKEN is not set.\n"
            "1. Make a free Mapillary account and register an app at https://www.mapillary.com/dashboard/developers\n"
            "2. Copy its 'Client Token' (starts with MLY|).\n"
            '3. In PowerShell, in the same window you run this script:  $env:MAPILLARY_TOKEN = "MLY|..."\n'
            "   (This lasts only for that window. Do not put it in a file, a commit or a chat.)")
    OUT.mkdir(parents=True, exist_ok=True)
    cache = OUT / "cells.jsonl"  # one finished top-level cell per line
    done = {}
    if cache.exists():
        for line in cache.read_text(encoding="utf-8").splitlines():
            entry = json.loads(line)
            done[tuple(entry["box"])] = entry["photos"]
    fetcher, report = Fetcher(token), {"splits": 0, "still_full": []}
    cells = tile()
    print(f"{len(cells)} cells, each {(cells[0][2] - cells[0][0]):.5f} x {(cells[0][3] - cells[0][1]):.5f} degrees", flush=True)
    with cache.open("a", encoding="utf-8") as out:
        for i, box in enumerate(cells, 1):
            key = tuple(round(v, 6) for v in box)
            if key in done:
                continue
            done[key] = collect(lambda b: fetcher.search(b, args.include_pano), box, report)
            out.write(json.dumps({"box": key, "photos": done[key]}) + "\n")
            out.flush()
            if i % 50 == 0:
                print(f"  {i}/{len(cells)} cells", flush=True)
    unique = {p["id"]: p for photos in done.values() for p in photos}  # cells share edges
    rows = sorted((to_row(p) for p in unique.values()), key=lambda r: (r["sequence_id"], r["captured_at"]))
    with (OUT / "metadata.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    summarise(rows)
    print(f"cells split because they were full: {report['splits']}")
    if report["still_full"]:
        print(f"WARNING: {len(report['still_full'])} tiny cells are still full, so some photos are missing there")
    print(f"wrote {OUT / 'metadata.csv'}")
    print("STOP: no images were downloaded. Waiting for your OK.")


if __name__ == "__main__":
    main()
