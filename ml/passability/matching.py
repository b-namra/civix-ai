"""Match flood records to road stretches, as MAPPING.md plans, for the records that can be matched.

Only records with a coordinate are matched (location_precision point or area). A
record's `latitude` and `longitude` are a locality for `area` and a spot for `point`,
so the output is a candidate *set* of stretches, never one guessed road:

  point -> stretches within POINT_M of the coordinate, status "probable"
  area  -> stretches within AREA_M of the coordinate, status "area_only" (a zone)

Records with no coordinate (segment, unspecified, unlocated) are not matched and get
status "unmatched". The OSM extract does not contain Pangdur, Takurche or Bhattedanda,
so the Kanti Lokpath rows cannot be placed. Output: D:/civix-passability/road_matches.csv
No news text is read or written: only ids, dates, coordinates and precision.
"""
import csv
import sys
from pathlib import Path

import numpy as np
from pyproj import Transformer
from scipy.spatial import cKDTree

RECORDS = Path(__file__).parents[1] / "records" / "records.csv"
STRETCHES = Path("D:/civix-passability/osm/stretches.csv")
OUT = Path("D:/civix-passability/road_matches.csv")
POINT_M, AREA_M = 60.0, 400.0
TO_UTM = Transformer.from_crs(4326, 32645, always_xy=True)


def load_vertices(path=STRETCHES):
    ids, xs, ys = [], [], []
    with open(path, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            xy = np.array([[float(v) for v in p.split()] for p in row["coords"].split(";")])
            x, y = TO_UTM.transform(xy[:, 0], xy[:, 1])
            ids += [row["stretch_id"]] * len(x)
            xs += list(x)
            ys += list(y)
    return np.array(ids), cKDTree(np.c_[xs, ys])


def match(records, ids, tree):
    out = []
    for r in records:
        if r["location_precision"] not in ("point", "area"):
            out.append((r["id"], r["date"], "", "unmatched", "", 0))
            continue
        radius = POINT_M if r["location_precision"] == "point" else AREA_M
        x, y = TO_UTM.transform(float(r["longitude"]), float(r["latitude"]))
        near = tree.query_ball_point([x, y], radius)
        found = sorted(set(ids[near]))
        status = "probable" if r["location_precision"] == "point" else "area_only"
        if not found:
            out.append((r["id"], r["date"], "", "unmatched", r["location_precision"], 0))
        for sid in found:
            out.append((r["id"], r["date"], sid, status, r["location_precision"], len(found)))
    return out


def main():
    with open(RECORDS, encoding="utf-8", newline="") as f:
        records = list(csv.DictReader(f))
    ids, tree = load_vertices()
    rows = match(records, ids, tree)
    with open(OUT, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["record_id", "date", "stretch_id", "match_status", "location_precision", "n_candidates"])
        w.writerows(rows)
    by = {}
    for rid, _, sid, st, _, _ in rows:
        by.setdefault(rid, (st, 0))
        by[rid] = (st, by[rid][1] + (1 if sid else 0))
    counts = {}
    for st, _ in by.values():
        counts[st] = counts.get(st, 0) + 1
    print(counts, len(rows), "rows")


if __name__ == "__main__":
    sys.exit(main())
