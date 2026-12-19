"""Rain features per grid point and date from the cached IMERG daily files.

Features for date E at one grid point (mm, UTC days; see fetch_imerg.py):
  rain_d0 = day E, rain_d1 = day E-1, rain_sum3 = E-2..E, rain_sum7 = E-6..E, rain_max7 = largest of those 7.
Missing days stay NaN. A missing day inside a sum makes the sum NaN, never a smaller number.
"""
import json
from datetime import date, timedelta
from pathlib import Path

import numpy as np

CACHE = Path("D:/civix-passability/imerg")


def load_series():
    """{(lat, lon): {date: mm}} with POWER's -999 fill value dropped."""
    out = {}
    for path in sorted(CACHE.glob("imerg_*.json")):
        d = json.loads(path.read_text(encoding="utf-8"))
        lon, lat = d["geometry"]["coordinates"][:2]
        _, la, lo = path.stem.split("_")
        vals = d["properties"]["parameter"]["IMERG_PRECTOT"]
        out[(float(la), float(lo))] = {
            date(int(k[:4]), int(k[4:6]), int(k[6:])): v for k, v in vals.items() if v > -900}
    return out


def features(series, day):
    days = [day - timedelta(n) for n in range(7)]
    v = [series.get(x, np.nan) for x in days]
    return {
        "rain_d0": v[0], "rain_d1": v[1],
        "rain_sum3": float(np.sum(v[:3])), "rain_sum7": float(np.sum(v)),
        "rain_max7": float(np.max(v)) if not np.isnan(v).any() else np.nan,
    }


def nearest_point(series_by_point, lat, lon):
    pts = list(series_by_point)
    d = [(p[0] - lat) ** 2 + (p[1] - lon) ** 2 for p in pts]
    return pts[int(np.argmin(d))]
