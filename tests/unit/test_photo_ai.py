"""Photo AI interface: decoding a YOLO ONNX output, loading from config, what a photo means.

No model is used here: the detector is faked or its raw output is written by hand.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pytest

from app.domain.enums import RoadCondition
from app.infrastructure.config import settings
from app.photoai import detector as detector_module
from app.photoai.detector import Detection, _names_and_version, decode_yolo, load_detector
from app.photoai.jobs import CLASS_CONDITION, photo_ai_view, road_condition
from app.photoai.models import PhotoAssessment


@pytest.fixture(autouse=True)
def _fresh_detector() -> Iterator[None]:
    load_detector.cache_clear()
    yield
    load_detector.cache_clear()


def _output(rows: list[tuple[float, float, float, float, list[float]]]) -> np.ndarray:
    """A YOLO-style 1 x (4 + classes) x N array from (cx, cy, w, h, scores) rows."""
    table = np.array([[cx, cy, w, h, *scores] for cx, cy, w, h, scores in rows], dtype=float)
    return table.T[None]


def test_yolo_output_is_decoded_with_letterbox_undone_and_overlaps_merged() -> None:
    # A 1280x640 photo letterboxed into 640x640: scale 0.5, 160 px of padding top and bottom.
    output = _output(
        [
            (320, 320, 64, 64, [0.9, 0.1]),  # a pothole in the middle
            (324, 322, 64, 64, [0.8, 0.1]),  # the same pothole again: merged away
            (100, 200, 40, 40, [0.05, 0.6]),  # a crack
            (500, 400, 40, 40, [0.1, 0.1]),  # too weak: dropped
        ]
    )
    found = decode_yolo(
        output,
        ["pothole", "longitudinal crack"],
        scale=0.5,
        pad_x=0,
        pad_y=160,
        width=1280,
        height=640,
        min_confidence=0.25,
    )
    assert [(d.label, round(d.confidence, 2)) for d in found] == [
        ("pothole", 0.9),
        ("longitudinal crack", 0.6),
    ]
    x1, y1, x2, y2 = found[0].box
    assert (round(x1, 3), round(y1, 3), round(x2, 3), round(y2, 3)) == (0.45, 0.4, 0.55, 0.6)
    assert found[0].as_dict()["box"] == [0.45, 0.4, 0.55, 0.6]


def test_a_class_count_mismatch_is_refused() -> None:
    with pytest.raises(detector_module.PhotoAIUnavailable):
        decode_yolo(
            _output([(1, 1, 1, 1, [0.9, 0.1, 0.1])]),
            ["only", "two"],
            scale=1,
            pad_x=0,
            pad_y=0,
            width=10,
            height=10,
            min_confidence=0.1,
        )


def test_photo_ai_is_off_and_says_why_without_a_usable_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "civix_damage_model", None)
    status = load_detector()
    assert status.detector is None and status.reason == "CIVIX_DAMAGE_MODEL is not set"

    load_detector.cache_clear()
    monkeypatch.setattr(settings, "civix_damage_model", str(tmp_path / "missing.onnx"))
    reason = load_detector().reason or ""
    assert "No model file" in reason or "onnxruntime is not installed" in reason

    load_detector.cache_clear()
    fake = tmp_path / "broken.onnx"
    fake.write_bytes(b"not a model")
    status = load_detector()
    assert status.detector is None and status.reason


def test_class_names_and_version_come_from_metadata_or_a_sidecar(tmp_path: Path) -> None:
    model = tmp_path / "rdd.onnx"
    model.write_bytes(b"weights")
    names, version = _names_and_version(
        model, {"names": "{0: 'longitudinal crack', 1: 'pothole'}", "version": "8.3"}
    )
    assert names == ["longitudinal crack", "pothole"] and version.startswith("8.3+")
    (tmp_path / "rdd.json").write_text(
        json.dumps({"names": ["a", "b"], "model_version": "rdd-baseline-19ep"}), encoding="utf-8"
    )
    names, version = _names_and_version(model, {})
    assert names == ["a", "b"] and version.startswith("rdd-baseline-19ep+")
    model.write_bytes(b"other weights")
    assert _names_and_version(model, {})[1] != version  # the hash tells two files apart


def test_what_a_detected_class_means_for_getting_through() -> None:
    crack = Detection("longitudinal crack", 0.95, (0, 0, 1, 1))
    pothole = Detection("Pothole", 0.7, (0, 0, 1, 1))
    tree = Detection("fallen tree", 0.6, (0, 0, 1, 1))
    assert road_condition([crack]) is None  # cracks say nothing about passing
    assert road_condition([crack, pothole]) == (RoadCondition.DIFFICULT, 0.7)
    assert road_condition([pothole, tree]) == (RoadCondition.DIFFICULT, 0.7)  # strongest wins
    assert road_condition([tree]) == (RoadCondition.IMPASSABLE, 0.6)


def test_the_final_models_crack_class_gives_no_road_evidence_and_pothole_is_unchanged(
    tmp_path: Path,
) -> None:
    crack = Detection("crack", 0.95, (0, 0, 1, 1))
    pothole = Detection("pothole", 0.6, (0, 0, 1, 1))
    assert road_condition([crack]) is None
    assert road_condition([Detection("Crack", 0.9, (0, 0, 1, 1))]) is None
    # the strongest detection that means something wins: the pothole, as before
    assert road_condition([crack, pothole]) == (RoadCondition.DIFFICULT, 0.6)
    assert road_condition([pothole]) == (RoadCondition.DIFFICULT, 0.6)
    assert "crack" not in CLASS_CONDITION
    # each detection is stored with its report category
    assert crack.as_dict()["category"] == "road_damage"
    assert pothole.as_dict()["category"] == "road_damage"
    # the two-class model loads as a contract 1.0 model
    model = tmp_path / "best.onnx"
    model.write_bytes(b"weights")
    names, _ = _names_and_version(model, {"names": "{0: 'pothole', 1: 'crack'}"})
    assert names == ["pothole", "crack"]


def test_what_a_report_says_about_its_photos() -> None:
    assert photo_ai_view(0, [], "off") is None
    assert photo_ai_view(2, [], "CIVIX_DAMAGE_MODEL is not set") == {
        "status": "not_assessed",
        "reason": "CIVIX_DAMAGE_MODEL is not set",
        "photos": 2,
    }
    assert photo_ai_view(1, [], None) == {"status": "pending", "photos": 1}
    row = PhotoAssessment(
        status="ASSESSED",
        model_version="m+1",
        detections=[{"class": "pothole", "confidence": 0.8, "box": [0, 0, 1, 1]}],
        road_condition="DIFFICULT",
    )
    view = photo_ai_view(1, [row], None)
    assert view is not None and view["status"] == "assessed"
    assert view["detections"][0]["class"] == "pothole" and view["model_version"] == "m+1"


def test_the_worker_runs_the_photo_and_rain_jobs() -> None:
    from app.celery_entry import celery_app

    assert {"civix.assess_photos", "civix.ingest_rain", "civix.process_outbox"} <= set(
        celery_app.tasks
    )
    schedule = celery_app.conf.beat_schedule
    assert schedule["assess-photos"]["task"] == "civix.assess_photos"
    assert schedule["ingest-rain"]["task"] == "civix.ingest_rain"


def test_the_job_does_nothing_when_photo_ai_is_off(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    from app.photoai.worker import run_once

    monkeypatch.setattr(settings, "civix_damage_model", None)
    assert asyncio.run(run_once()) is None


def _tiny_yolo_onnx(path: Path) -> None:
    """A stand-in 'model' built in the test: whatever the photo, it reports one pothole."""
    onnx = pytest.importorskip("onnx")
    from onnx import TensorProto, helper

    raw = _output([(320, 320, 64, 64, [0.05, 0.92]), (322, 321, 60, 60, [0.05, 0.85])]).astype(
        np.float32
    )
    photo = helper.make_tensor_value_info("images", TensorProto.FLOAT, [1, 3, 640, 640])
    out = helper.make_tensor_value_info("output0", TensorProto.FLOAT, list(raw.shape))
    # ReduceSum(photo) * 0 + constant: uses the input, so the graph is a real function of it.
    nodes = [
        helper.make_node("ReduceSum", ["images"], ["total"], keepdims=0),
        helper.make_node("Mul", ["total", "zero"], ["nothing"]),
        helper.make_node("Add", ["answer", "nothing"], ["output0"]),
    ]
    initial = [
        helper.make_tensor("zero", TensorProto.FLOAT, [], [0.0]),
        helper.make_tensor("answer", TensorProto.FLOAT, list(raw.shape), raw.flatten().tolist()),
    ]
    graph = helper.make_graph(nodes, "tiny", [photo], [out], initial)
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)])
    model.ir_version = 8
    meta = model.metadata_props.add()
    meta.key, meta.value = "names", "{0: 'longitudinal crack', 1: 'pothole'}"
    onnx.save(model, str(path))


def test_a_real_onnx_file_runs_through_the_detector(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("onnxruntime")
    import io

    from PIL import Image

    path = tmp_path / "tiny.onnx"
    _tiny_yolo_onnx(path)
    monkeypatch.setattr(settings, "civix_damage_model", str(path))
    status = load_detector()
    assert status.reason is None and status.detector is not None
    photo = io.BytesIO()
    Image.new("RGB", (1280, 640), (90, 90, 90)).save(photo, format="JPEG")
    [found] = status.detector.detect(photo.getvalue())
    assert found.label == "pothole" and round(found.confidence, 2) == 0.92
    assert [round(v, 2) for v in found.box] == [0.45, 0.4, 0.55, 0.6]
    assert status.detector.model_version.startswith("tiny+")
