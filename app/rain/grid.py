"""The valley rain grid: square cells of ``settings.rain_grid_cell_deg`` over the routing bounds."""

from __future__ import annotations

import math
from dataclasses import dataclass

from app.infrastructure.config import settings


@dataclass(frozen=True)
class Cell:
    cell_id: str
    latitude: float  # centre
    longitude: float


def _size() -> float:
    return settings.rain_grid_cell_deg


def cell_id_for(latitude: float, longitude: float) -> str | None:
    """The id of the cell holding the point, or None outside the valley bounds."""
    bounds = settings.routing_bounds
    if not (
        bounds["south"] <= latitude <= bounds["north"]
        and bounds["west"] <= longitude <= bounds["east"]
    ):
        return None
    size = _size()
    row = min(math.floor((latitude - bounds["south"]) / size), _rows() - 1)
    col = min(math.floor((longitude - bounds["west"]) / size), _cols() - 1)
    return f"r{row}c{col}"


def _rows() -> int:
    bounds = settings.routing_bounds
    return max(1, math.ceil((bounds["north"] - bounds["south"]) / _size() - 1e-9))


def _cols() -> int:
    bounds = settings.routing_bounds
    return max(1, math.ceil((bounds["east"] - bounds["west"]) / _size() - 1e-9))


def cells() -> list[Cell]:
    """Every cell of the grid, with its centre."""
    bounds, size = settings.routing_bounds, _size()
    found = []
    for row in range(_rows()):
        for col in range(_cols()):
            lat = min(bounds["south"] + (row + 0.5) * size, bounds["north"])
            lon = min(bounds["west"] + (col + 0.5) * size, bounds["east"])
            found.append(Cell(f"r{row}c{col}", round(lat, 5), round(lon, 5)))
    return found
