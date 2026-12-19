"""Which road stretches and rain cells a saved area or a planned trip covers."""

from __future__ import annotations

import math

from app.infrastructure.config import settings
from app.rain.grid import cell_id_for, cells
from app.routing.network import RoadNetwork
from app.routing.types import CalculatedRoute, RoutePoint


def _metres(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    dy = (lat2 - lat1) * 111_320.0
    dx = (lon2 - lon1) * 111_320.0 * math.cos(math.radians((lat1 + lat2) / 2))
    return math.hypot(dx, dy)


def area_stretches(network: RoadNetwork, lat: float, lon: float, radius_m: float) -> list[str]:
    found = network._stretches_near(RoutePoint(lat, lon), radius_m)
    return sorted(network.stretches[index].id for index in found)


def area_cells(lat: float, lon: float, radius_m: float) -> list[str]:
    """Grid cells whose centre is in the circle (widened by half a cell), plus the centre's."""
    half_cell_m = settings.rain_grid_cell_deg * 111_320.0 * math.sqrt(2) / 2
    found = {
        c.cell_id
        for c in cells()
        if _metres(lat, lon, c.latitude, c.longitude) <= radius_m + half_cell_m
    }
    centre = cell_id_for(lat, lon)
    if centre:
        found.add(centre)
    return sorted(found)


def trip_stretches(route: CalculatedRoute) -> list[str]:
    return sorted({e.physical_segment_id for e in route.edges if e.physical_segment_id})


def trip_cells(route: CalculatedRoute) -> list[str]:
    return sorted(
        {c for p in route.coordinates if (c := cell_id_for(p.latitude, p.longitude)) is not None}
    )
