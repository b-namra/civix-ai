"""Valley incidents from the BIPAD portal (Government of Nepal), cached raw on D:.

Open JSON API, no login; the portal serves no robots.txt (it returns its web app). I found
no published licence or rate limit, so: three districts x seven hazards, 3 seconds apart,
pages of 400, whole raw answers cached. Only a handful of fields are later used.
Source: BIPAD Portal, bipadportal.gov.np, Government of Nepal.
"""
import json
import sys
import time
from pathlib import Path

import requests

CACHE = Path("D:/civix-passability/bipad")
DISTRICTS = {27: "Kathmandu", 28: "Lalitpur", 29: "Bhaktapur"}
HAZARDS = {11: "flood", 17: "landslide", 14: "heavy_rain", 28: "inundation", 5: "bridge_collapse", 29: "soil_erosion", 19: "rainfall"}
START, END = "2021-06-01T00:00:00+05:45", "2026-12-18T23:59:59+05:45"
H = {"User-Agent": "civix-ai-student-research/1.0"}


def main():
    CACHE.mkdir(parents=True, exist_ok=True)
    total = 0
    for d, dn in DISTRICTS.items():
        for h, hn in HAZARDS.items():
            path = CACHE / f"incidents_{dn}_{hn}.json"
            if path.exists():
                continue
            rows, offset = [], 0
            while True:
                r = requests.get("https://bipadportal.gov.np/api/v1/incident/", headers=H, timeout=120, params={
                    "hazard": h, "district": d, "incident_on__gt": START, "incident_on__lt": END,
                    "limit": 400, "offset": offset, "expand": "loss"})
                r.raise_for_status()
                page = r.json()["results"]
                rows += page
                time.sleep(3)
                if len(page) < 400:
                    break
                offset += 400
            path.write_text(json.dumps(rows), encoding="utf-8")
            total += len(rows)
            print(f"{dn} {hn}: {len(rows)} incidents", flush=True)
    print("new incidents fetched:", total)


if __name__ == "__main__":
    sys.exit(main())
