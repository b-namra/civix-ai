"""Geometry serialization helpers for the application layer."""

from __future__ import annotations

from typing import Any

from geoalchemy2.shape import to_shape

from app.application.schemas import GeoPointModel


def geometry_to_point(element: Any | None) -> GeoPointModel | None:
    """Convert a PostGIS ``WKBElement`` into a simple :class:`GeoPointModel`."""
    if element is None:
        return None
    point = to_shape(element)
    return GeoPointModel(latitude=point.y, longitude=point.x)


__all__ = ["geometry_to_point"]
