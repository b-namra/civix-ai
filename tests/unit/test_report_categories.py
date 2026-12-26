"""One category set for reports and photo AI, with every older category still readable."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.application.ai_contract import AIAnalysisResult, read_analysis
from app.application.core_schemas import IncidentReviewCreate, ObservationCreate
from app.domain.enums import IncidentCategory, ReportCategory, RoadCondition
from app.domain.report_categories import (
    DEFAULT_INCIDENT,
    PHOTO_CLASSES_V2,
    REPORT_CATEGORY,
    photo_category,
    report_category,
)
from app.photoai import detector
from app.photoai.detector import Detection, PhotoAIUnavailable
from app.photoai.jobs import road_condition

ORDER = ["road_damage", "garbage", "illegal_dumping", "waterlogging", "obstruction", "other"]


def test_the_six_categories_are_in_the_photo_classifiers_order() -> None:
    assert [c.value for c in ReportCategory] == ORDER
    assert [c.value for c in PHOTO_CLASSES_V2] == ORDER


def test_every_stored_category_maps_to_one_report_category() -> None:
    assert set(REPORT_CATEGORY) == set(IncidentCategory)
    expected = {
        "POTHOLE": "road_damage",
        "SINKHOLE": "road_damage",
        "INFRASTRUCTURE_DAMAGE": "road_damage",
        "FLOOD": "waterlogging",
        "FALLEN_TREE": "obstruction",
        "CONSTRUCTION_DISRUPTION": "obstruction",
        "LANDSLIDE": "obstruction",
        "UTILITY_DISRUPTION": "other",
        "GARBAGE": "garbage",
        "ILLEGAL_DUMPING": "illegal_dumping",
    }
    for old, new in expected.items():
        assert report_category(old) == ReportCategory(new)
    # Each report category's default incident category maps back to it.
    for category, stored in DEFAULT_INCIDENT.items():
        assert REPORT_CATEGORY[stored] is category
    assert report_category(None) is None and report_category("NOT_A_CATEGORY") is None


def _report(category: str) -> ObservationCreate:
    return ObservationCreate(
        category_suggested=category, latitude=27.7, longitude=85.3, observed_at=datetime.now(UTC)
    )


@pytest.mark.parametrize(
    ("sent", "stored"),
    [
        ("garbage", IncidentCategory.GARBAGE),
        ("obstruction", IncidentCategory.ROAD_OBSTRUCTION),
        ("road_damage", IncidentCategory.ROAD_DAMAGE),
        ("Waterlogging", IncidentCategory.WATERLOGGING),
        ("FALLEN_TREE", IncidentCategory.FALLEN_TREE),  # an older client keeps working
        ("POTHOLE", IncidentCategory.POTHOLE),
    ],
)
def test_reports_take_the_six_names_and_the_old_ones(sent: str, stored: IncidentCategory) -> None:
    assert _report(sent).category_suggested is stored


def test_an_unknown_category_is_still_refused() -> None:
    with pytest.raises(ValidationError):
        _report("spaceship")
    assert IncidentReviewCreate(
        decision="CORRECTED", category_correction="garbage"
    ).category_correction is (IncidentCategory.GARBAGE)


def _base(**extra: object) -> dict[str, object]:
    return {
        "model_version": "test",
        "input_media_hash": "a" * 64,
        "inference_timestamp": datetime.now(UTC).isoformat(),
        **extra,
    }


def test_contract_v2_predicts_a_report_category_and_stores_its_incident_category() -> None:
    result = AIAnalysisResult.model_validate(_base(predicted_category="obstruction"))
    assert result.contract_version == "2.0"
    assert result.predicted_class is IncidentCategory.ROAD_OBSTRUCTION

    scored = AIAnalysisResult.model_validate(_base(class_scores=[0.1, 0.7, 0.1, 0.0, 0.05, 0.05]))
    assert scored.predicted_category is ReportCategory.GARBAGE  # index 1 in the v2 order

    with pytest.raises(ValidationError):
        AIAnalysisResult.model_validate(_base(class_scores=[0.5, 0.5]))
    with pytest.raises(ValidationError):  # a stored class must belong to the category
        AIAnalysisResult.model_validate(
            _base(predicted_category="garbage", predicted_class="POTHOLE")
        )


def test_a_contract_v1_result_is_still_read() -> None:
    old = read_analysis(_base(contract_version="1.0", predicted_class="FALLEN_TREE"))
    assert old.contract_version == "2.0"
    assert old.predicted_category is ReportCategory.OBSTRUCTION
    assert old.predicted_class is IncidentCategory.FALLEN_TREE  # the finer category is kept


def test_photo_labels_old_and_new_have_a_report_category() -> None:
    assert photo_category("Obstruction") is ReportCategory.OBSTRUCTION
    assert photo_category("D40") is ReportCategory.ROAD_DAMAGE
    assert photo_category("fallen tree") is ReportCategory.OBSTRUCTION
    assert photo_category("cat") is None
    assert photo_category("crack") is ReportCategory.ROAD_DAMAGE  # final damage model
    assert photo_category("Crack") is ReportCategory.ROAD_DAMAGE
    assert photo_category("pothole") is ReportCategory.ROAD_DAMAGE
    found = Detection("garbage", 0.9, (0.1, 0.1, 0.2, 0.2)).as_dict()
    assert found["category"] == "garbage"
    assert road_condition([Detection("obstruction", 0.8, (0, 0, 1, 1))]) == (
        RoadCondition.DIFFICULT,
        0.8,
    )
    assert road_condition([Detection("garbage", 0.9, (0, 0, 1, 1))]) is None


def test_a_v2_model_must_list_the_classes_in_order(tmp_path: Path) -> None:
    model = tmp_path / "best.onnx"
    model.write_bytes(b"not really a model")
    sidecar = tmp_path / "best.json"
    sidecar.write_text(json.dumps({"contract_version": "2.0", "names": ORDER}))
    names, _ = detector._names_and_version(model, {})
    assert names == ORDER
    sidecar.write_text(json.dumps({"contract_version": "2.0", "names": list(reversed(ORDER))}))
    with pytest.raises(PhotoAIUnavailable, match="in order"):
        detector._names_and_version(model, {})
    sidecar.write_text(json.dumps({"names": ["pothole", "crack"]}))  # a 1.0 model still loads
    assert detector._names_and_version(model, {})[0] == ["pothole", "crack"]
