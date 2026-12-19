"""Fetch historical hourly rain for a replay scenario from the Open-Meteo archive.

    python scripts/fetch_replay_rain.py kathmandu_flood_2024_09_28

Run it once on a machine with internet access. It reads the scenario's ``rain``
block (point, dates), asks https://archive-api.open-meteo.com/v1/archive for hourly
precipitation in Asia/Kathmandu time, and writes ``<REPLAY_RAIN_DIR>/<name>.json``
(default ``data/replay-rain/``, which git ignores). ``POST /replay/scenarios/<name>``
then adds the rain as hourly RAINFALL events.

Open-Meteo is free for non-commercial use, needs no key, and its data is CC BY 4.0:
show "Weather data by Open-Meteo.com" wherever the rain is shown.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import replay_scenarios  # noqa: E402

ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("scenario")
    args = parser.parse_args()
    scenario = replay_scenarios.load(args.scenario)
    rain = scenario["rain"]
    point = rain["points"][0]
    response = httpx.get(
        ARCHIVE,
        params={
            "latitude": point["lat"],
            "longitude": point["lon"],
            "start_date": rain["from"],
            "end_date": rain["to"],
            "hourly": "precipitation",
            "timezone": "Asia/Kathmandu",
        },
        timeout=30,
    )
    response.raise_for_status()
    data = response.json()
    offset = int(data.get("utc_offset_seconds", 20700))
    sign = "+" if offset >= 0 else "-"
    zone = f"{sign}{abs(offset) // 3600:02d}:{abs(offset) % 3600 // 60:02d}"
    hourly = [
        {"at": f"{time}:00{zone}", "mm": mm}
        for time, mm in zip(data["hourly"]["time"], data["hourly"]["precipitation"], strict=True)
    ]
    out = replay_scenarios.rain_file(scenario["name"])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(
            {
                "provider": rain["provider"],
                "attribution": rain["attribution"],
                "point": point,
                "model_point": {
                    "lat": data.get("latitude"),
                    "lon": data.get("longitude"),
                    "elevation_m": data.get("elevation"),
                },
                "units": data.get("hourly_units", {}).get("precipitation", "mm"),
                "fetched_at": datetime.now(UTC).isoformat(),
                "hourly": hourly,
            },
            indent=1,
        ),
        encoding="utf-8",
    )
    total = sum(h["mm"] or 0 for h in hourly)
    print(f"Wrote {out}: {len(hourly)} hours, {total:.1f} mm in all")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
