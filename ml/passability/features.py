"""Per-stretch terrain and road features. Output: D:/civix-passability/features/stretch_features.csv

Every feature is blank (NaN) when it cannot be computed. Nothing is filled with a guess.
Terrain: Copernicus GLO-30 (see fetch_dem.py). Waterways and roads: OpenStreetMap, ODbL.
"""
import csv
import sys
from pathlib import Path

import numpy as np
import rasterio
from pyproj import Transformer
from scipy import ndimage
from scipy.spatial import cKDTree

D = Path("D:/civix-passability")
TERRAIN = D / "terrain"
OUT = D / "features"
TO_UTM = Transformer.from_crs(4326, 32645, always_xy=True)
HIGHWAY_RANK = {  # bigger = more important road
    "motorway": 9, "motorway_link": 9, "trunk": 8, "trunk_link": 8, "primary": 7, "primary_link": 7,
    "secondary": 6, "secondary_link": 6, "tertiary": 5, "tertiary_link": 5, "unclassified": 4,
    "residential": 3, "living_street": 3, "road": 3, "service": 2, "track": 1,
}
PAVED = {"paved", "asphalt", "concrete", "concrete:plates", "concrete:lanes", "paving_stones", "sett", "bricks"}
LAYERS = ["dem", "slope_deg", "hand_m", "upstream_km2", "depression_m", "dist_dem_stream_m", "tpi_300m"]


def load_layers():
    arrays = {}
    for name in LAYERS:
        with rasterio.open(TERRAIN / f"{name}.tif") as src:
            arrays[name] = src.read(1)
            transform = src.transform
    arrays["hand_m"] = np.where(arrays["hand_m"] < 0, 0, arrays["hand_m"])  # negative = DEM pit, not below the stream
    # a stream cell next to the road counts: take the 3x3 maximum of upstream area
    arrays["upstream_km2"] = ndimage.maximum_filter(arrays["upstream_km2"], size=3)
    return arrays, transform


def waterway_tree(path=D / "osm" / "waterways.csv", step=20.0):
    pts = []
    with open(path, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            xy = np.array([[float(v) for v in p.split()] for p in row["coords"].split(";")])
            x, y = TO_UTM.transform(xy[:, 0], xy[:, 1])
            for i in range(len(x) - 1):
                n = max(1, int(np.hypot(x[i + 1] - x[i], y[i + 1] - y[i]) // step))
                t = np.linspace(0, 1, n, endpoint=False)
                pts.append(np.c_[x[i] + t * (x[i + 1] - x[i]), y[i] + t * (y[i + 1] - y[i])])
    return cKDTree(np.vstack(pts))


def _stat(values, fn):
    values = values[np.isfinite(values)]
    return float(fn(values)) if values.size else float("nan")


def stretch_row(row, arrays, inv, tree, shape):
    xy = np.array([[float(v) for v in p.split()] for p in row["coords"].split(";")])
    col, rr = inv * (xy[:, 0], xy[:, 1])
    rows_, cols_ = np.floor(rr).astype(int), np.floor(col).astype(int)
    ok = (rows_ >= 0) & (rows_ < shape[0]) & (cols_ >= 0) & (cols_ < shape[1])
    out = {"stretch_id": row["stretch_id"], "length_m": float(row["length_m"]),
           "lat": float(row["lat"]), "lon": float(row["lon"])}
    for name in LAYERS:
        v = arrays[name][rows_[ok], cols_[ok]] if ok.any() else np.array([])
        out[name + "_mean"] = _stat(v, np.mean)
        if name in ("slope_deg", "depression_m", "upstream_km2"):
            out[name + "_max"] = _stat(v, np.max)
        if name in ("hand_m", "dist_dem_stream_m", "dem", "tpi_300m"):
            out[name + "_min"] = _stat(v, np.min)
    x, y = TO_UTM.transform(xy[:, 0], xy[:, 1])
    out["dist_osm_waterway_m"] = float(tree.query(np.c_[x, y])[0].min())
    out["highway_rank"] = HIGHWAY_RANK.get(row["highway"], 0)
    out["is_bridge"] = int(row["bridge"] not in ("", "no"))
    out["is_tunnel"] = int(row["tunnel"] not in ("", "no"))
    out["paved"] = 1 if row["surface"] in PAVED else (0 if row["surface"] else float("nan"))
    out["has_name"] = int(bool(row["name"] or row["name_ne"]))
    return out


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    arrays, transform = load_layers()
    inv = ~transform
    tree = waterway_tree()
    shape = arrays["dem"].shape
    rows = []
    with open(D / "osm" / "stretches.csv", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            rows.append(stretch_row(row, arrays, inv, tree, shape))
    cols = list(rows[0])
    with open(OUT / "stretch_features.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, cols, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print(len(rows), "stretches,", len(cols), "columns")


if __name__ == "__main__":
    sys.exit(main())
