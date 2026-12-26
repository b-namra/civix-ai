"""The rules behind "suggested severity" and "suggested priority". All weights live here.

These suggestions are **suggested by rules**, not AI. They only sort the staff queue:
they never close a road, send an alert, or change trust, routing or anything that reads
``Incident.severity_score`` / ``priority_score`` (the values staff set). A staff value
always wins and is never overwritten.

How it works, in points:

* **Severity (0-100)** = the category's base + photo evidence (road damage only) +
  rain and flood-prone road (waterlogging only). Shown as low (under 40), medium
  (40-69) or high (70 and up), the same bands as the service targets.
* **Priority (0-100)** = half the severity points + separate people reporting + road
  class + a hospital or school nearby + how long it has been open.
* An input that isn't known adds nothing and is **listed as missing**; it is never
  guessed. Severity stays "Not scored yet" until the category has at least one piece
  of evidence beyond a single report (a checked photo for road damage, a rain reading
  for waterlogging, or two separate people reporting), and priority follows severity.

Change a weight here and bump ``RULES_VERSION``; every incident is scored again on the
next run.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

RULES_VERSION = "triage-rules-1"

# ---------------------------------------------------------------- severity

#: Base severity points by incident category.
CATEGORY_POINTS: dict[str, int] = {
    "POTHOLE": 30,
    "ROAD_DAMAGE": 30,
    "SINKHOLE": 55,
    "LANDSLIDE": 55,
    "FLOOD": 50,
    "ROAD_OBSTRUCTION": 40,
    "FALLEN_TREE": 40,
    "WATERLOGGING": 30,
    "INFRASTRUCTURE_DAMAGE": 30,
    "UTILITY_DISRUPTION": 25,
    "CONSTRUCTION_DISRUPTION": 20,
    "ILLEGAL_DUMPING": 15,
    "GARBAGE": 10,
    "OTHER": 10,
}
#: Categories whose photos the damage model can read (potholes and cracks).
PHOTO_CATEGORIES = frozenset({"POTHOLE", "ROAD_DAMAGE", "SINKHOLE"})
#: Categories where recent rain and a flood-prone road make it worse.
RAIN_CATEGORIES = frozenset({"WATERLOGGING", "FLOOD"})

#: Points per pothole the photo check found (on the best photo), and the most it adds.
POINTS_PER_POTHOLE = 10
MAX_POTHOLE_POINTS = 30
#: A pothole's box as a share of the photo: at least this is "large" / "medium".
LARGE_POTHOLE_SHARE = 0.10
MEDIUM_POTHOLE_SHARE = 0.03
LARGE_POTHOLE_POINTS = 15
MEDIUM_POTHOLE_POINTS = 5
#: A crack alone counts little.
CRACK_POINTS = 5

#: Rain in the long window (24 h): at least this many mm adds these points.
HEAVY_RAIN_MM = 50.0
HEAVY_RAIN_POINTS = 20
SOME_RAIN_MM = 20.0
SOME_RAIN_POINTS = 10
#: A road ranked at least this flood-prone (relative percentile) adds these points.
FLOOD_PRONE_PERCENTILE = 80
FLOOD_PRONE_POINTS = 10

#: Severity bands (points), the same thresholds as the service targets' 0.4 and 0.7.
MEDIUM_FROM = 40
HIGH_FROM = 70

# ---------------------------------------------------------------- priority

#: Severity points count this much toward priority.
SEVERITY_SHARE = 0.5
#: Separate people reporting (signed-in accounts, "me too" included): (at least, points).
PEOPLE_POINTS: tuple[tuple[int, int], ...] = ((5, 15), (3, 10), (2, 5))
#: Road class of the nearest mapped road within ``ROAD_NEAR_M`` (OSM highway class).
ROAD_NEAR_M = 30.0
ROAD_CLASS_POINTS: dict[str, int] = {
    "motorway": 15,
    "trunk": 15,
    "primary": 15,
    "secondary": 10,
    "tertiary": 6,
    "unclassified": 3,
    "residential": 3,
    "living_street": 2,
    "service": 1,
}
#: A hospital or clinic, or a school, college or university, within this distance.
FACILITY_NEAR_M = 300.0
HEALTH_TYPES = frozenset({"hospital", "clinic"})
SCHOOL_TYPES = frozenset({"school", "college", "university"})
HEALTH_POINTS = 10
SCHOOL_POINTS = 6
#: Days open: (at least, points).
AGE_POINTS: tuple[tuple[int, int], ...] = ((30, 10), (7, 6), (2, 3))


@dataclass(frozen=True)
class Inputs:
    """What is known about one incident. ``None`` means not known (listed as missing)."""

    category: str
    people: int
    reports_without_account: int
    age_days: float
    #: Photo check: None when no photo was checked yet (or photo AI is off).
    potholes: int | None = None
    largest_pothole_share: float | None = None
    cracks: int | None = None
    photos_checked: int = 0
    photos_waiting: int = 0
    #: None when the road map isn't loaded; "" when no mapped road is within reach.
    road_class: str | None = None
    #: None when the facility map isn't loaded.
    near_health: str | None = None
    near_school: str | None = None
    facilities_loaded: bool = False
    #: None when the rain feed is down or stale.
    rain_mm_24h: float | None = None
    flood_prone_percentile: int | None = None


@dataclass
class Score:
    points: int = 0
    reasons: list[dict[str, Any]] = field(default_factory=list)

    def add(self, points: int | float, text: str) -> None:
        points = math.floor(points + 0.5)  # halves round up: 32.5 is 33
        self.points += points
        self.reasons.append({"points": points, "text": text})


def band(points: int) -> str:
    if points >= HIGH_FROM:
        return "high"
    if points >= MEDIUM_FROM:
        return "medium"
    return "low"


def _words(category: str) -> str:
    return category.replace("_", " ").lower()


def severity(i: Inputs, missing: list[str]) -> tuple[Score, bool]:
    """Severity points and reasons, and whether enough is known to score it."""
    s = Score()
    s.add(
        CATEGORY_POINTS.get(i.category, CATEGORY_POINTS["OTHER"]),
        f"{_words(i.category).capitalize()} reported",
    )
    evidence = i.people >= 2
    if i.category in PHOTO_CATEGORIES:
        if i.potholes is None:
            waiting = " (a photo is waiting to be checked)" if i.photos_waiting else ""
            missing.append(f"Photo check{waiting}")
        else:
            evidence = True
            if i.potholes:
                n = min(i.potholes * POINTS_PER_POTHOLE, MAX_POTHOLE_POINTS)
                s.add(n, f"Photo check found {i.potholes} pothole{'s' if i.potholes > 1 else ''}")
                share = i.largest_pothole_share or 0.0
                if share >= LARGE_POTHOLE_SHARE:
                    s.add(LARGE_POTHOLE_POINTS, "A large pothole fills much of the photo")
                elif share >= MEDIUM_POTHOLE_SHARE:
                    s.add(MEDIUM_POTHOLE_POINTS, "A medium-sized pothole in the photo")
            elif i.cracks:
                s.add(CRACK_POINTS, "Photo check found cracks only (a crack counts little)")
            else:
                s.add(0, "Photo check found no potholes or cracks")
    if i.category in RAIN_CATEGORIES:
        if i.rain_mm_24h is None:
            missing.append("Recent rain (the rain feed is not available)")
        else:
            evidence = True
            if i.rain_mm_24h >= HEAVY_RAIN_MM:
                s.add(HEAVY_RAIN_POINTS, f"Heavy rain here: {i.rain_mm_24h:.0f} mm in 24 hours")
            elif i.rain_mm_24h >= SOME_RAIN_MM:
                s.add(SOME_RAIN_POINTS, f"Rain here: {i.rain_mm_24h:.0f} mm in 24 hours")
            else:
                s.add(0, f"Little rain here: {i.rain_mm_24h:.0f} mm in 24 hours")
        if i.flood_prone_percentile is None:
            missing.append("Flood-prone ranking of the road")
        elif i.flood_prone_percentile >= FLOOD_PRONE_PERCENTILE:
            s.add(
                FLOOD_PRONE_POINTS,
                "The road ranks as flood-prone "
                f"(relative, {i.flood_prone_percentile}th percentile)",
            )
    s.points = max(0, min(100, s.points))
    return s, evidence


def priority(i: Inputs, severity_points: int, missing: list[str]) -> Score:
    p = Score()
    p.add(severity_points * SEVERITY_SHARE, f"Half of the suggested severity ({severity_points})")
    people = next((pts for least, pts in PEOPLE_POINTS if i.people >= least), 0)
    text = f"{i.people} separate {'person' if i.people == 1 else 'people'} reported it"
    if i.reports_without_account:
        extra = i.reports_without_account
        text += (
            f" (plus {extra} report{'s' if extra > 1 else ''} without an account,"
            " not counted as separate people)"
        )
    p.add(people, text)
    if i.road_class is None:
        missing.append("Road class (the road map is not loaded)")
    elif i.road_class == "":
        p.add(0, f"No mapped road within {ROAD_NEAR_M:.0f} m")
    else:
        p.add(ROAD_CLASS_POINTS.get(i.road_class, 0), f"On a {i.road_class.replace('_', ' ')} road")
    if not i.facilities_loaded:
        missing.append("Nearby hospitals and schools (the facility map is not loaded)")
    else:
        if i.near_health:
            p.add(HEALTH_POINTS, f"{i.near_health} is within {FACILITY_NEAR_M:.0f} m")
        if i.near_school:
            p.add(SCHOOL_POINTS, f"{i.near_school} is within {FACILITY_NEAR_M:.0f} m")
        if not i.near_health and not i.near_school:
            p.add(0, f"No hospital or school within {FACILITY_NEAR_M:.0f} m")
    days = int(i.age_days)
    age = next((pts for least, pts in AGE_POINTS if days >= least), 0)
    p.add(age, f"Open for {days} day{'s' if days != 1 else ''}" if days else "Reported today")
    p.points = max(0, min(100, p.points))
    return p


def suggest(i: Inputs) -> dict[str, Any]:
    """The whole suggestion, as stored on the incident and shown to staff."""
    missing: list[str] = []
    sev, enough = severity(i, missing)
    if not enough:
        return {
            "status": "NOT_SCORED",
            "label": "Not scored yet",
            "basis": "SUGGESTED_BY_RULES",
            "rules_version": RULES_VERSION,
            "why_not": (
                "Only one person has reported it and nothing else is known yet"
                if i.category not in PHOTO_CATEGORIES | RAIN_CATEGORIES
                else "Only one person has reported it and the evidence it needs is missing"
            ),
            "severity": None,
            "priority": None,
            "missing": missing,
        }
    pri = priority(i, sev.points, missing)
    return {
        "status": "SCORED",
        "label": "Suggested by rules",
        "basis": "SUGGESTED_BY_RULES",
        "rules_version": RULES_VERSION,
        "why_not": None,
        "severity": {
            "value": round(sev.points / 100, 2),
            "points": sev.points,
            "band": band(sev.points),
            "reasons": sev.reasons,
        },
        "priority": {
            "value": round(pri.points / 100, 2),
            "points": pri.points,
            "reasons": pri.reasons,
        },
        "missing": missing,
    }


__all__ = ["RULES_VERSION", "Inputs", "band", "suggest"]
