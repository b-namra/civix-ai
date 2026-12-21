"""Ready-made replay scenarios: past events described by place, played by ``/replay``.

A scenario names places (a point and a label), not road stretch ids, so it works on
any imported map: :func:`resolve` snaps each place to the nearest mapped road within
``snap_max_m`` and reports what it found, and leaves out what lies off the map.

Rules for a scenario file:

* ``official_reports`` carry published sources that name the official who said so,
  summarised in our own words (no quoted text), and say what kind of report each is:
  ``CLOSED``, ``REPORTED_IMPASSABLE`` or ``DISRUPTED`` (see ``replay.OFFICIAL_KINDS``);
  ``placement: inferred`` marks a road we chose for a statement that named none;
* ``press_reports`` name no official: each counts as one unofficial voice (a
  ``press:`` reporter), which alone can never make a road likely blocked;
* citizen reports are synthetic, say so, and use ``synthetic-`` reporter labels;
* rain comes only from a fetched cache file (``scripts/fetch_replay_rain.py``); no
  rain numbers are written into the scenario.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from app.infrastructure.config import Settings, settings
from app.roadevidence.replay import OFFICIAL_KINDS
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
    counts: dict[str, int] = field(default_factory=dict)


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


MAX_ALONG_STRETCHES = 60


def _along(network: RoadNetwork, point: dict[str, float], along: dict[str, Any]) -> list[str]:
    """Every stretch of the named roads within ``within_m`` of the point.

    Used where a source describes a road (a river corridor road) rather than one spot.
    The road names come from the map itself, so nothing is placed on a road the map
    doesn't have; the radius and the cap keep it to the part of the road described.
    """
    names = {str(n).casefold() for n in along.get("roads", [])}
    within = float(along.get("within_m", 1000))
    if not names or within <= 0:
        raise ScenarioError("'along' needs road names and a positive within_m")
    lat0, lon0 = float(point["lat"]), float(point["lon"])
    cos_lat = math.cos(math.radians(lat0))
    found: list[tuple[float, str]] = []
    for index, stretch in enumerate(network.stretches):
        if network.road_name(index).casefold() not in names:
            continue
        lon, lat = stretch.coords[len(stretch.coords) // 2]
        dist = math.hypot((lat - lat0) * 111_320, (lon - lon0) * 111_320 * cos_lat)
        if dist <= within:
            found.append((dist, stretch.id))
    return [sid for _, sid in sorted(found)[:MAX_ALONG_STRETCHES]]


def _inside(point: dict[str, float], bounds: dict[str, float]) -> bool:
    lat, lon = float(point["lat"]), float(point["lon"])
    return bounds["south"] <= lat <= bounds["north"] and bounds["west"] <= lon <= bounds["east"]


def default_bounds() -> dict[str, float]:
    """The routing area a fresh install uses (not whatever this server is set to)."""
    factory = Settings.model_fields["routing_bounds"].default_factory
    return dict(factory()) if factory else dict(settings.routing_bounds)  # type: ignore[call-arg]


def resolve(scenario: dict[str, Any], network: RoadNetwork) -> Resolved:
    """Turn the scenario's places into replay events on this map."""
    limit = float(scenario.get("snap_max_m", 150))
    out = Resolved()
    sources = {s["id"]: s for s in scenario.get("sources", [])}
    bounds = default_bounds()
    counts = {
        "official_reports": 0,
        "official_inside_default_area": 0,
        "closure_orders_inside_default_area": 0,
        "inferred_placements_inside_default_area": 0,
        "press_reports": 0,
        "press_inside_default_area": 0,
    }
    for item in scenario.get("official_reports", []):
        cited = [sources[i] for i in item.get("sources", []) if i in sources]
        if not cited or not item.get("official_source"):
            raise ScenarioError(f"Official report {item.get('id')} needs a listed source")
        kind = str(item.get("official_kind", "CLOSED")).upper()
        if kind not in OFFICIAL_KINDS:
            raise ScenarioError(f"Official report {item.get('id')} has an unknown kind")
        inside = _inside(item["point"], bounds)
        counts["official_reports"] += 1
        counts["official_inside_default_area"] += inside
        counts["closure_orders_inside_default_area"] += inside and kind == "CLOSED"
        counts["inferred_placements_inside_default_area"] += inside and (
            item.get("placement") == "inferred"
        )
        entry = {
            "kind": "OFFICIAL_REPORT",
            "official_kind": kind,
            "id": item["id"],
            "place": item["place"],
            "at": item["at"],
            "official_source": item["official_source"],
            "summary": item.get("summary"),
            "placement": item.get("placement", "named"),
            "placement_note": item.get("placement_note"),
            "sources": cited,
            "inside_default_area": inside,
        }
        hit = _snap(network, item["point"], limit)
        if hit is None:
            out.off_map.append(entry)
            continue
        stretch_ids = [hit["stretch_id"]]
        if item.get("along"):
            stretch_ids = _along(network, item["point"], item["along"]) or stretch_ids
            hit = hit | {
                "stretch_id": stretch_ids[0],
                "road": network.road_name(network.stretch_index[stretch_ids[0]]),
            }
        out.placed.append(entry | hit | {"stretch_ids": stretch_ids})
        for stretch_id in stretch_ids:
            out.events.append(
                {
                    "type": "CLOSURE",
                    "official_kind": kind,
                    "at": item["at"],
                    "stretch_id": stretch_id,
                    "until": item.get("until"),
                    "cause": "FLOOD",
                }
            )
    for item in scenario.get("press_reports", []):
        cited = [sources[i] for i in item.get("sources", []) if i in sources]
        if not cited:
            raise ScenarioError(f"Press report {item.get('id')} needs a listed source")
        inside = _inside(item["point"], bounds)
        counts["press_reports"] += 1
        counts["press_inside_default_area"] += inside
        entry = {
            "kind": "PRESS_REPORT",
            "id": item["id"],
            "place": item["place"],
            "at": item["at"],
            "summary": item.get("summary"),
            "sources": cited,
            "inside_default_area": inside,
        }
        hit = _snap(network, item["point"], limit)
        if hit is None:
            out.off_map.append(entry)
            continue
        out.placed.append(entry | hit | {"condition": item["condition"]})
        out.events.append(
            {
                "type": "REPORT",
                "at": item["at"],
                "stretch_id": hit["stretch_id"],
                "condition": item["condition"],
                "reporter": f"press:{item['id']}",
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
    out.counts = counts
    out.rain = _rain(scenario, sorted({e["stretch_id"] for e in out.events}), out.events)
    return out


def trip_check(
    scenario: dict[str, Any], network: RoadNetwork, resolved: Resolved
) -> dict[str, Any] | None:
    """Does the trip's normal route (before any event) use a road the scenario affects?"""
    trip = scenario.get("trip")
    if not trip:
        return None
    from app.roadevidence.replay import _route

    start = datetime.fromisoformat(scenario["starts_at"])
    planned = _route(network, [], trip, start)
    affected = {s for p in resolved.placed for s in p.get("stretch_ids", [p["stretch_id"]])}
    on_route = sorted(affected & set(planned.get("stretches", [])))
    return {
        "crosses_affected_road": bool(on_route),
        "affected_stretches_on_route": on_route,
        "places_on_route": sorted(
            {
                p["place"]
                for p in resolved.placed
                if set(p.get("stretch_ids", [p["stretch_id"]])) & set(on_route)
            }
        ),
    }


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
