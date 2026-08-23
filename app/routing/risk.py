"""Configurable, scientifically honest prototype flood-risk grid."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from app.infrastructure.config import settings

FRAMES = ("-3H", "-1H", "NOW", "+1H", "+3H", "+6H")
FRAME_RAINFALL = {"-3H": 0.15, "-1H": 0.35, "NOW": 0.62, "+1H": 0.74, "+3H": 0.91, "+6H": 0.68}


@dataclass(frozen=True)
class RiskScore:
    score: float
    level: str
    contributions: dict[str, float]


def calculate_risk(factors: dict[str, float | None]) -> RiskScore:
    """Renormalize configured weights across factors that actually exist."""
    available = {
        key: max(0.0, min(1.0, value))
        for key, value in factors.items()
        if value is not None and key in settings.flood_risk_weights
    }
    weight_total = sum(settings.flood_risk_weights[key] for key in available)
    contributions = (
        {
            key: value * settings.flood_risk_weights[key] / weight_total
            for key, value in available.items()
        }
        if weight_total
        else {}
    )
    score = sum(contributions.values())
    level = (
        "CRITICAL"
        if score >= 0.75
        else "HIGH"
        if score >= 0.55
        else "MODERATE"
        if score >= 0.3
        else "LOW"
    )
    return RiskScore(score=score, level=level, contributions=contributions)


def build_demo_grid(frame: str) -> dict[str, Any]:
    """Build a reproducible 400 m-class grid with explicitly simulated inputs."""
    selected = frame if frame in FRAMES else "NOW"
    bounds = settings.routing_bounds
    lat_step = settings.flood_grid_cell_m / 111_320
    mid_lat = (bounds["south"] + bounds["north"]) / 2
    lon_step = settings.flood_grid_cell_m / (111_320 * math.cos(math.radians(mid_lat)))
    features: list[dict[str, Any]] = []
    row = 0
    lat = bounds["south"]
    while lat < bounds["north"]:
        col = 0
        lon = bounds["west"]
        while lon < bounds["east"]:
            # Deterministic spatial susceptibility for visual/demo testing only.
            corridor = max(0.0, 1.0 - abs((lat + lon) - 112.985) / 0.035)
            static = max(0.0, min(1.0, 0.18 + corridor * 0.55))
            risk = calculate_risk(
                {
                    "rainfall": FRAME_RAINFALL[selected],
                    "station_signal": None,
                    "river_proximity": None,
                    "static_susceptibility": static,
                }
            )
            features.append(
                {
                    "type": "Feature",
                    "id": f"{selected}-{row}-{col}",
                    "properties": {
                        "risk_score": round(risk.score, 4),
                        "risk_level": risk.level,
                        "confidence": "LOW",
                        "frame": selected,
                        "frame_type": "PREDICTED"
                        if selected.startswith("+")
                        else "OBSERVED_WINDOW"
                        if selected.startswith("-")
                        else "MODELLED_CURRENT",
                        "contributing_factors": risk.contributions,
                        "source_category": "MODELLED",
                    },
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [
                            [
                                [lon, lat],
                                [lon + lon_step, lat],
                                [lon + lon_step, lat + lat_step],
                                [lon, lat + lat_step],
                                [lon, lat],
                            ]
                        ],
                    },
                }
            )
            lon += lon_step
            col += 1
        lat += lat_step
        row += 1
    return {
        "type": "FeatureCollection",
        "features": features,
        "metadata": {
            "frame": selected,
            "cell_size_m": settings.flood_grid_cell_m,
            "source": "MODELLED_DEMO",
            "weights": settings.flood_risk_weights,
            "missing_factors": ["station_signal", "river_proximity"],
            "disclaimer": (
                "Prototype susceptibility grid; not actual flood extent, predicted depth, "
                "or an official flood map."
            ),
        },
    }
