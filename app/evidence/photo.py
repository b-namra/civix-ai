"""Turn one photo-model result into a road condition the trust rules understand.

The result follows the photo model's contract (``ml/photo/contract.json``,
``contract_version`` 1.0.0): per-vehicle passability and standing-water depth,
each with ``assessed`` and a ``confidence``. Anything the model did not assess
is ignored, and a result that assessed nothing useful gives no evidence at
all. The app runs no model here; it only reads the numbers.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.domain.enums import RoadCondition

CONTRACT_VERSION = "1.0.0"
_DEPTH = {
    "none": RoadCondition.PASSABLE,
    "ankle": RoadCondition.SHALLOW,
    "knee": RoadCondition.DIFFICULT,
    "above_knee": RoadCondition.DANGEROUS,
}
_SEVERITY = list(RoadCondition)  # PASSABLE ... IMPASSABLE, mildest first


class PhotoResultError(ValueError):
    pass


def _signal(block: Any) -> tuple[str, float] | None:
    if not isinstance(block, Mapping) or block.get("assessed") is not True:
        return None
    value, confidence = block.get("value"), block.get("confidence")
    if value in (None, "unsure") or not isinstance(confidence, int | float):
        return None
    if not 0.0 <= float(confidence) <= 1.0:
        raise PhotoResultError("confidence must be between 0 and 1")
    return str(value), float(confidence)


def condition_from_prediction(
    prediction: Mapping[str, Any], vehicle: str = "car"
) -> tuple[RoadCondition, float] | None:
    """``(condition, confidence)`` from a photo result, or ``None`` if it says nothing."""
    if prediction.get("contract_version") != CONTRACT_VERSION:
        raise PhotoResultError(f"expected photo contract_version {CONTRACT_VERSION}")
    if not prediction.get("model_version"):
        raise PhotoResultError("model_version is required")
    found: list[tuple[RoadCondition, float]] = []
    passability = prediction.get("passability") or {}
    passable = _signal(passability.get(vehicle))
    if passable is not None:
        value, confidence = passable
        if value == "no":
            found.append((RoadCondition.IMPASSABLE, confidence))
        elif value == "yes":
            found.append((RoadCondition.PASSABLE, confidence))
    depth = _signal(prediction.get("water_depth"))
    if depth is not None and depth[0] in _DEPTH:
        found.append((_DEPTH[depth[0]], depth[1]))
    if not found:
        return None
    return max(found, key=lambda pair: (_SEVERITY.index(pair[0]), pair[1]))
