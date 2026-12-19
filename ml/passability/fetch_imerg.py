"""Daily IMERG rain on a 0.1 degree grid over the valley, through the NASA POWER API.

Source: NASA GPM IMERG (final run) served by NASA POWER, no login. One request per
grid point for the whole span, 6 seconds apart, raw answers cached on D:.
Days are UTC days (the only choice POWER allows for IMERG): UTC day D runs from
05:45 Nepal time on D to 05:45 on D+1. Credit: NASA GPM IMERG; NASA POWER.
"""
import json
import sys
import time
from pathlib import Path

import requests

CACHE = Path("D:/civix-passability/imerg")
LATS = [27.5, 27.6, 27.7, 27.8, 27.9]
LONS = [85.1, 85.2, 85.3, 85.4, 85.5, 85.6]
START, END = "20210601", "20261130"
URL = "https://power.larc.nasa.gov/api/temporal/daily/point"


def main():
    CACHE.mkdir(parents=True, exist_ok=True)
    for lat in LATS:
        for lon in LONS:
            path = CACHE / f"imerg_{lat}_{lon}.json"
            if path.exists():
                continue
            r = requests.get(URL, params={
                "parameters": "IMERG_PRECTOT", "community": "AG", "longitude": lon, "latitude": lat,
                "start": START, "end": END, "format": "JSON", "time-standard": "utc"},
                headers={"User-Agent": "civix-ai-student-research/1.0"}, timeout=120)
            r.raise_for_status()
            path.write_text(r.text, encoding="utf-8")
            print(lat, lon, len(r.text), flush=True)
            time.sleep(6)


if __name__ == "__main__":
    sys.exit(main())
