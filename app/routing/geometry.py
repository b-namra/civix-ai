"""Small dependency-light geographic helpers for route safety checks."""

from __future__ import annotations

import math

from app.routing.types import RoutePoint

EARTH_RADIUS_M = 6_371_000.0


def haversine_m(a: RoutePoint, b: RoutePoint) -> float:
    lat1, lat2 = math.radians(a.latitude), math.radians(b.latitude)
    dlat = lat2 - lat1
    dlon = math.radians(b.longitude - a.longitude)
    value = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return EARTH_RADIUS_M * 2 * math.atan2(math.sqrt(value), math.sqrt(1 - value))


def _xy(point: RoutePoint, ref_lat: float) -> tuple[float, float]:
    return (
        math.radians(point.longitude) * EARTH_RADIUS_M * math.cos(math.radians(ref_lat)),
        math.radians(point.latitude) * EARTH_RADIUS_M,
    )


def _orientation(a: tuple[float, float], b: tuple[float, float], c: tuple[float, float]) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _segments_intersect(
    a: tuple[float, float], b: tuple[float, float], c: tuple[float, float], d: tuple[float, float]
) -> bool:
    return (
        _orientation(a, b, c) * _orientation(a, b, d) <= 0
        and _orientation(c, d, a) * _orientation(c, d, b) <= 0
    )


def _point_segment_distance(
    p: tuple[float, float], a: tuple[float, float], b: tuple[float, float]
) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    if dx == 0 and dy == 0:
        return math.hypot(p[0] - a[0], p[1] - a[1])
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy)))
    return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))


def polyline_distance_m(first: tuple[RoutePoint, ...], second: tuple[RoutePoint, ...]) -> float:
    """Return minimum local-projection distance between two short WGS84 polylines."""
    if len(first) < 2 or len(second) < 2:
        return float("inf")
    ref_lat = sum(p.latitude for p in (*first, *second)) / (len(first) + len(second))
    axy, bxy = [_xy(p, ref_lat) for p in first], [_xy(p, ref_lat) for p in second]
    minimum = float("inf")
    for i in range(len(axy) - 1):
        for j in range(len(bxy) - 1):
            a, b, c, d = axy[i], axy[i + 1], bxy[j], bxy[j + 1]
            if _segments_intersect(a, b, c, d):
                return 0.0
            minimum = min(
                minimum,
                _point_segment_distance(a, c, d),
                _point_segment_distance(b, c, d),
                _point_segment_distance(c, a, b),
                _point_segment_distance(d, a, b),
            )
    return minimum
