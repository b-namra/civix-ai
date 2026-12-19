"""Try to map the 28 Sep 2024 flood from Sentinel-1 and label road stretches. Experimental.

Data: Sentinel-1 RTC (gamma0, 10 m) from the Microsoft Planetary Computer STAC API, read by
window with a public read token (no login). Contains modified Copernicus Sentinel data 2024.
Method: change detection between a same-orbit scene before the rain and the first scene
after it. Water is dark (low VV) and a flood is a *drop* from the before scene.

Limit that decides everything: Sentinel-1 did not see the valley between 27 Sep 00:11 UTC
(before the main rain) and 2 Oct 00:19 UTC, 4 days after the peak. So this finds water still
standing or mud wet on 2 Oct, not the extent of 28 Sep. Labels are kept in their own file.
"""
import csv
import json
import sys
from pathlib import Path

import numpy as np
import rasterio
import requests
from pyproj import Transformer
from rasterio.warp import transform_bounds
from rasterio.windows import from_bounds
from scipy import ndimage

D = Path("D:/civix-passability")
OUT = D / "sar"
STAC = "https://planetarycomputer.microsoft.com/api/stac/v1/search"
TOKEN = "https://planetarycomputer.microsoft.com/api/sas/v1/token/sentinel-1-rtc"
BBOX = (85.15, 27.52, 85.60, 27.86)  # west south east north
RES = 20.0
HEADERS = {"User-Agent": "civix-ai-student-research/1.0"}
# (name, before date, after date). Same orbit inside each pair.
PAIRS = {
    "desc19_oct02": ("2024-09-20", "2024-10-02"),
    "asc85_oct06": ("2024-09-24", "2024-10-06"),
}
WATER_DB, DROP_DB, MAX_HAND, MAX_SLOPE = -17.0, 3.0, 15.0, 6.0


def items_for(day):
    r = requests.post(STAC, json={"collections": ["sentinel-1-rtc"], "bbox": list(BBOX),
                                  "datetime": f"{day}T00:00:00Z/{day}T23:59:59Z", "limit": 20},
                      headers=HEADERS, timeout=60)
    r.raise_for_status()
    return r.json()["features"]


def read_scene(item, token, band="vv"):
    href = item["assets"][band]["href"] + "?" + token
    with rasterio.open(href) as src:
        w, s, e, n = transform_bounds(4326, src.crs, *BBOX)
        res = src.res[0]
        shape = (int((n - s) / RES), int((e - w) / RES))
        win = from_bounds(w, s, e, n, src.transform)
        data = src.read(1, window=win, out_shape=shape, boundless=True, fill_value=np.nan,
                        resampling=rasterio.enums.Resampling.average)
    return data.astype("float32")


def mosaic(day, token, grid_shape):
    """Average all frames of one day on the shared grid; NaN where no frame covers."""
    acc = np.zeros(grid_shape, "float64")
    cnt = np.zeros(grid_shape, "int32")
    for item in items_for(day):
        a = read_scene(item, token)
        if a.shape != grid_shape:
            a = np.array(rasterio.warp.reproject if False else a)[: grid_shape[0], : grid_shape[1]]
        ok = np.isfinite(a) & (a > 0)
        acc[ok] += a[ok]
        cnt[ok] += 1
    out = np.full(grid_shape, np.nan, "float32")
    out[cnt > 0] = (acc[cnt > 0] / cnt[cnt > 0]).astype("float32")
    return out


def to_db(lin):
    """3x3 mean in linear power, then dB. NaN where fewer than half the window has data."""
    frac = ndimage.uniform_filter(np.isfinite(lin).astype("float32"), 3)
    mean = ndimage.uniform_filter(np.where(np.isfinite(lin), lin, 0), 3) / np.maximum(frac, 1e-6)
    db = 10 * np.log10(np.maximum(mean, 1e-6))
    db[frac < 0.5] = np.nan
    return db


def flood_mask(before_db, after_db, hand, slope):
    valid = np.isfinite(before_db) & np.isfinite(after_db)
    flagged = (valid & (after_db < WATER_DB) & ((before_db - after_db) > DROP_DB)
               & (before_db >= WATER_DB) & (hand < MAX_HAND) & (slope < MAX_SLOPE))
    return flagged, valid


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    token = requests.get(TOKEN, headers=HEADERS, timeout=60).json()["token"]
    first = items_for(PAIRS["desc19_oct02"][1])
    if not first:
        raise SystemExit("no scene")
    with rasterio.open(first[0]["assets"]["vv"]["href"] + "?" + token) as src:
        w, s, e, n = transform_bounds(4326, src.crs, *BBOX)
        crs = src.crs
    shape = (int((n - s) / RES), int((e - w) / RES))
    transform = rasterio.transform.from_bounds(w, s, e, n, shape[1], shape[0])
    print("grid", shape, crs)
    # terrain on the same grid
    layers = {}
    for name in ("hand_m", "slope_deg"):
        with rasterio.open(D / "terrain" / f"{name}.tif") as src:
            dst = np.full(shape, np.nan, "float32")
            rasterio.warp.reproject(rasterio.band(src, 1), dst, dst_transform=transform, dst_crs=crs,
                                    resampling=rasterio.enums.Resampling.bilinear)
            layers[name] = dst
    layers["hand_m"] = np.where(layers["hand_m"] < 0, 0, layers["hand_m"])
    flags, valids = {}, {}
    for name, (before, after) in PAIRS.items():
        b, a = to_db(mosaic(before, token, shape)), to_db(mosaic(after, token, shape))
        both = np.isfinite(b) & np.isfinite(a)
        print(name, "coverage", f"{100 * both.mean():.1f}%", "pixels with drop>3dB",
              f"{100 * ((b - a) > 3)[both].mean():.2f}%", "after<-17dB", f"{100 * (a < WATER_DB)[both].mean():.2f}%",
              "median dB before/after", float(np.nanmedian(b)), float(np.nanmedian(a)))
        f, v = flood_mask(b, a, layers["hand_m"], layers["slope_deg"])
        flags[name], valids[name] = f, v
        print(name, "valid", int(v.sum()), "flagged", int(f.sum()), f"({100 * f.sum() / max(v.sum(), 1):.2f}% of valid)")
        np.save(OUT / f"flood_{name}.npy", f)
        np.save(OUT / f"valid_{name}.npy", v)
    json.dump({"crs": str(crs), "transform": list(transform)[:6], "shape": shape}, open(OUT / "grid.json", "w"))


if __name__ == "__main__":
    sys.exit(main())
