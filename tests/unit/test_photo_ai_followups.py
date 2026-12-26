"""Photo AI follow-ups without a database: the per-photo view of stored results, old
results included, and where the score threshold comes from."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.infrastructure.config import settings
from app.photoai.detector import PhotoAIUnavailable, min_confidence_for
from app.photoai.jobs import photo_ai_view
from app.photoai.models import PhotoAssessment


def _row(asset: uuid.UUID, status: str, detections: list[dict[str, object]]) -> PhotoAssessment:
    return PhotoAssessment(
        media_asset_id=asset,
        observation_id=uuid.uuid4(),
        status=status,
        model_version="m1",
        detections=detections,
        road_condition="DIFFICULT" if detections else None,
        assessed_at=datetime.now(UTC),
    )


def test_old_results_without_a_photo_id_on_each_box_read_the_new_way() -> None:
    a, b = uuid.uuid4(), uuid.uuid4()
    old_box = {
        "class": "pothole",
        "category": "road_damage",
        "confidence": 0.9,
        "box": [0.1, 0.1, 0.2, 0.2],
    }
    rows = [_row(b, "FAILED", []), _row(a, "ASSESSED", [old_box])]
    view = photo_ai_view(2, rows, None, [str(a), str(b)])
    assert view is not None
    assert [p["media_asset_id"] for p in view["per_photo"]] == [str(a), str(b)]
    assert [p["status"] for p in view["per_photo"]] == ["assessed", "failed"]
    assert view["detections"][0]["media_asset_id"] == str(a)
    assert view["photos_assessed"] == 1 and view["status"] == "assessed"
    # without the report's order, positions are unknown but every box still has its photo
    unordered = photo_ai_view(2, rows, None)
    assert unordered is not None and {p["position"] for p in unordered["per_photo"]} == {None}


def test_the_threshold_comes_from_the_environment_then_the_model_then_025(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = tmp_path / "best.onnx"
    monkeypatch.setattr(settings, "photo_ai_min_confidence", None)
    assert min_confidence_for(model) == (0.25, "default")
    (tmp_path / "best.json").write_text(json.dumps({"recommended_min_confidence": 0.4}))
    assert min_confidence_for(model) == (0.4, "model")
    monkeypatch.setattr(settings, "photo_ai_min_confidence", 0.3)
    assert min_confidence_for(model) == (0.3, "environment")
    monkeypatch.setattr(settings, "photo_ai_min_confidence", 0.25)  # set to the default
    assert min_confidence_for(model) == (0.25, "environment")  # still wins


def test_the_environment_variable_counts_as_set_even_at_025(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.infrastructure.config import Settings

    monkeypatch.setenv("PHOTO_AI_MIN_CONFIDENCE", "0.25")
    assert Settings().photo_ai_min_confidence == 0.25
    monkeypatch.delenv("PHOTO_AI_MIN_CONFIDENCE")
    assert Settings().photo_ai_min_confidence is None


@pytest.mark.parametrize("bad", ["high", 1.5, -0.1])
def test_a_bad_recommended_threshold_keeps_the_model_from_loading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad: object
) -> None:
    monkeypatch.setattr(settings, "photo_ai_min_confidence", None)
    (tmp_path / "best.json").write_text(json.dumps({"recommended_min_confidence": bad}))
    with pytest.raises(PhotoAIUnavailable):
        min_confidence_for(tmp_path / "best.onnx")
