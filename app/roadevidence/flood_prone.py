"""How a road stretch shows as "flood-prone (relative)" in the app.

The risk table (``risk_table.py``) ranks stretches: ``risk`` is a percentile among
assessed stretches of how prone they are to a *reported* road problem, not a
probability of flooding, and it ignores rain. The app shows it as
**flood-prone (relative)**, with the same rain scale the rules use
(``rules.rain_scale``, a reporting-rate heuristic): with no rain the ranking is
shown but has no effect on any road's status; at the reporting-rate thresholds it
has its full (small, capped) effect. A stretch the model did not assess
(``assessed=false``), or with no row, shows nothing.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from app.roadevidence.rules import DEFAULT_PARAMS, Params, RainTotals, RiskReading, rain_scale

LABEL = "flood-prone (relative)"
NOTE = (
    "A relative ranking of how prone this road is to reported problems, compared with "
    "other roads in the valley. It is not a probability of flooding, and says nothing "
    "about a road being safe. Its effect is scaled by recent rain (a reporting-rate "
    "heuristic)."
)


def flood_prone(
    reading: RiskReading | None, rain: RainTotals | None, params: Params = DEFAULT_PARAMS
) -> dict[str, Any] | None:
    """The flood-prone block for one stretch, or None when there is nothing to show."""
    if reading is None or not reading.assessed:
        return None
    risk = min(1.0, max(0.0, reading.risk))
    confidence = min(params.risk_confidence_cap, max(0.0, reading.confidence))
    scale = rain_scale(rain, params)
    return {
        "label": LABEL,
        "percentile": round(100 * risk),
        "confidence": round(confidence, 3),
        "rain_scale": round(scale, 3),
        "rain_available": rain is not None and rain.available,
        "active": scale > 0.0,
        #: What it adds to the caution score now (``rules.assess``, before decay).
        "weight_now": round(params.risk_cap * risk * confidence * scale, 4),
        "note": NOTE,
    }


async def stretch_flood_prone(board: Any, stretch_id: str) -> dict[str, Any] | None:
    reading = await board.risk.latest(stretch_id)
    if reading is None or not reading.assessed:
        return None
    rain = await board.rain.totals(stretch_id, datetime.now(UTC), board.params)
    return flood_prone(reading, rain, board.params)


async def flood_prone_features(
    network: Any,
    board: Any,
    bbox: tuple[float, float, float, float],
    *,
    min_percentile: int,
    limit: int,
) -> dict[str, Any]:
    """A GeoJSON FeatureCollection of flood-prone stretches inside ``bbox`` (w, s, e, n)."""
    west, south, east, north = bbox
    features: list[dict[str, Any]] = []
    truncated = False
    now = datetime.now(UTC)
    for index, stretch in enumerate(network.stretches):
        lon, lat = stretch.coords[len(stretch.coords) // 2]
        if not (west <= lon <= east and south <= lat <= north):
            continue
        reading = await board.risk.latest(stretch.id)
        if reading is None or not reading.assessed or 100 * reading.risk < min_percentile:
            continue
        if len(features) >= limit:
            truncated = True
            break
        rain = await board.rain.totals(stretch.id, now, board.params)
        block = flood_prone(reading, rain, board.params)
        assert block is not None
        features.append(
            {
                "type": "Feature",
                "id": stretch.id,
                "properties": {
                    "road_stretch_id": stretch.id,
                    "name": network.road_name(index),
                    **{k: v for k, v in block.items() if k != "note"},
                },
                "geometry": {"type": "LineString", "coordinates": stretch.coords},
            }
        )
    return {
        "type": "FeatureCollection",
        "label": LABEL,
        "note": NOTE,
        "min_percentile": min_percentile,
        "truncated": truncated,
        "features": features,
    }
