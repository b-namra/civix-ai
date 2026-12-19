"""Ready-made replay scenarios: past events described by place, played by ``/replay``.

A scenario names places (a point and a label), not road stretch ids, so it works on
any imported map: :func:`resolve` snaps each place to the nearest mapped road within
``snap_max_m`` and reports what it found, and leaves out what lies off the map.

Rules for a scenario file:

* official closures carry the published source that names the official who said so;
* citizen reports are synthetic, say so, and use ``synthetic-`` reporter labels;
* rain comes only from a fetched cache file (``scripts/fetch_replay_rain.py``); no
  rain numbers are written into the scenario.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from app.infrastructure.config import settings
from app.routing.network import RoadNetwork, RoutingError
from app.routing.types import RoutePoint

SCENARIO_DIR = Path(__file__).parent


class ScenarioError(ValueError):
    pass


def available() -> list[dict[str, Any]]:
    found = []
    for path in sorted(SCENARIO_DIR.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        found.append(
            {
                "name": data["name"],
                "title": data["title"],
                "description": data["description"],
                "starts_at": data["starts_at"],
                "ends_at": data["ends_at"],
                "rain_loaded": rain_file(data["name"]).exists(),
            }
        )
    return found


def load(name: str) -> dict[str, Any]:
    if not name.replace("_", "").isalnum():
        raise ScenarioError("Unknown scenario")
    path = SCENARIO_DIR / f"{name}.json"
    if not path.exists():
        raise ScenarioError("Unknown scenario")
    return dict(json.loads(path.read_text(encoding="utf-8")))


def rain_file(name: str) -> Path:
    return Path(settings.replay_rain_dir) / f"{name}.json"


@dataclass
class Resolved:
    events: list[dict[str, Any]] = field(default_factory=list)
    placed: list[dict[str, Any]] = field(default_factory=list)
    off_map: list[dict[str, Any]] = field(default_factory=list)
    rain: dict[str, Any] = field(default_factory=dict)


def _snap(network: RoadNetwork, point: dict[str, float], limit_m: float) -> dict[str, Any] | None:
    try:
        snap = network.snap_any(RoutePoint(float(point["lat"]), float(point["lon"])))
    except RoutingError:
        return None
    if snap.distance_m > limit_m:
        return None
    return {
        "stretch_id": network.stretches[snap.stretch].id,
        "road": network.road_name(snap.stretch),
        "snap_m": round(snap.distance_m, 1),
    }


def resolve(scenario: dict[str, Any], network: RoadNetwork) -> Resolved:
    """Turn the scenario's places into replay events on this map."""
    limit = float(scenario.get("snap_max_m", 150))
    out = Resolved()
    sources = {s["id"]: s for s in scenario.get("sources", [])}
    for closure in scenario.get("closures", []):
        if closure.get("source") not in sources:
            raise ScenarioError(f"Closure {closure.get('id')} has no listed source")
        hit = _snap(network, closure["point"], limit)
        entry = {
            "kind": "OFFICIAL_CLOSURE",
            "id": closure["id"],
            "place": closure["place"],
            "at": closure["at"],
            "official_source": closure["official_source"],
            "source": sources[closure["source"]],
        }
        if hit is None:
            out.off_map.append(entry)
            continue
        out.placed.append(entry | hit)
        out.events.append(
            {
                "type": "CLOSURE",
                "at": closure["at"],
                "stretch_id": hit["stretch_id"],
                "until": closure.get("until"),
                "cause": "FLOOD",
            }
        )
    synthetic = scenario.get("synthetic_reports", {})
    for report in synthetic.get("reports", []):
        if not str(report.get("reporter", "")).startswith("synthetic-"):
            raise ScenarioError("Every scenario report must have a synthetic- reporter label")
        hit = _snap(network, report["point"], limit)
        entry = {"kind": "SYNTHETIC_REPORT", "place": report["place"], "at": report["at"]}
        if hit is None:
            out.off_map.append(entry)
            continue
        out.placed.append(entry | hit | {"condition": report["condition"]})
        out.events.append(
            {
                "type": "REPORT",
                "at": report["at"],
                "stretch_id": hit["stretch_id"],
                "condition": report["condition"],
                "reporter": report["reporter"],
            }
        )
    out.rain = _rain(scenario, sorted({e["stretch_id"] for e in out.events}), out.events)
    return out


def _rain(
    scenario: dict[str, Any], stretches: list[str], events: list[dict[str, Any]]
) -> dict[str, Any]:
    """Add hourly RAINFALL events from the fetched Open-Meteo cache, if there is one."""
    meta = scenario.get("rain", {})
    path = rain_file(scenario["name"])
    if not path.exists() or not stretches:
        return {
            "loaded": False,
            "provider": meta.get("provider"),
            "how": "Run scripts/fetch_replay_rain.py on a machine with internet access.",
        }
    cache = json.loads(path.read_text(encoding="utf-8"))
    start = datetime.fromisoformat(scenario["starts_at"]) - timedelta(hours=24)
    end = datetime.fromisoformat(scenario["ends_at"])
    hours = 0
    for item in cache.get("hourly", []):
        at = datetime.fromisoformat(item["at"])
        mm = item.get("mm")
        if mm is None or not (start <= at <= end):
            continue
        events.append(
            {
                "type": "RAINFALL",
                "at": at.isoformat(),
                "stretch_ids": stretches,
                "mm_per_hour": float(mm),
                "until": (at + timedelta(hours=1)).isoformat(),
            }
        )
        hours += 1
    return {
        "loaded": True,
        "provider": cache.get("provider", meta.get("provider")),
        "attribution": cache.get("attribution", meta.get("attribution")),
        "point": cache.get("point"),
        "fetched_at": cache.get("fetched_at"),
        "hours": hours,
        "total_mm": round(sum(e["mm_per_hour"] for e in events if e["type"] == "RAINFALL"), 1),
    }
