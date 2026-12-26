"""The road-damage detector interface, and an ONNX implementation for YOLO exports.

The model file is never in the repository. Its path comes from
``CIVIX_DAMAGE_MODEL``; when that is unset, missing or unloadable, photo AI is
off and every report says its photos were "not assessed" (with the reason).

The ONNX file is the plain Ultralytics export of a YOLO detector (see
``docs/photo-ai.md``): input ``1x3xSxS`` RGB in 0-1, output ``1 x (4 + classes) x N``
with centre-x, centre-y, width, height in input pixels and one score per class.
Class names come from the export's own metadata (``names``) or a ``<model>.json``
next to it (``{"names": [...], "model_version": "..."}``).

A model made for photo AI contract 2.0 says so in that file
(``"contract_version": "2.0"``); its classes must then be the six report
categories in the contract's order (``PHOTO_CLASSES_V2``), or it is not loaded.
Each detection is also given the report category its class means.

Pre-processing follows Ultralytics' own ``predict`` for a fixed-size export, so the
app finds the same boxes as ``yolo predict`` on the same photo:

* the photo is turned upright from its EXIF orientation first, as ``cv2.imread`` does,
  and boxes are fractions of the upright photo, as people see it;
* it is resized with bilinear interpolation without anti-aliasing (OpenCV's
  ``INTER_LINEAR``, done here in numpy), then padded with grey (114) to a square,
  split as Ultralytics splits it;
* overlapping boxes of one class are merged at IoU 0.7 (``PHOTO_AI_NMS_IOU``), and
  a box needs a score above the threshold: ``PHOTO_AI_MIN_CONFIDENCE`` when it is
  set, else the model's ``recommended_min_confidence`` in its ``.json``, else 0.25.
"""

from __future__ import annotations

import ast
import hashlib
import io
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from app.domain.report_categories import PHOTO_CLASSES_V2, photo_category
from app.infrastructure.config import settings


@dataclass(frozen=True)
class Detection:
    label: str
    confidence: float
    #: x1, y1, x2, y2 as fractions (0-1) of the photo's width and height.
    box: tuple[float, float, float, float]

    def as_dict(self) -> dict[str, Any]:
        category = photo_category(self.label)
        return {
            "class": self.label,
            "category": category.value if category else None,
            "confidence": round(self.confidence, 4),
            "box": [round(v, 4) for v in self.box],
        }


class Detector(Protocol):
    model_version: str

    def detect(self, image: bytes) -> list[Detection]:
        """Damage found in one photo (JPEG or PNG bytes), strongest first."""
        ...


@dataclass(frozen=True)
class DetectorStatus:
    detector: Detector | None
    reason: str | None  # why photo AI is off, when it is


class PhotoAIUnavailable(RuntimeError):
    pass


def open_upright(image: bytes) -> np.ndarray:
    """The photo as an RGB ``H x W x 3`` uint8 array, turned upright from its EXIF
    orientation (all eight values), so it reads as people see it."""
    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(image)) as opened:
        upright = ImageOps.exif_transpose(opened)
        pixels: np.ndarray = np.asarray(upright.convert("RGB"), dtype=np.uint8)
    return pixels


def resize_linear(pixels: np.ndarray, new_w: int, new_h: int) -> np.ndarray:
    """Bilinear resize without anti-aliasing, as OpenCV's ``INTER_LINEAR``.

    Pixel centres sit at +0.5 and edges are repeated. Pillow's own bilinear and bicubic
    filters average over a wider area when shrinking, which gives a softer image than
    the one the model was trained and checked on."""
    height, width = pixels.shape[:2]
    if (width, height) == (new_w, new_h):
        return pixels

    def axis(src: int, dst: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        pos = np.clip((np.arange(dst) + 0.5) * (src / dst) - 0.5, 0, src - 1)
        low = np.floor(pos).astype(np.intp)
        high = np.minimum(low + 1, src - 1)
        return low, high, (pos - low).astype(np.float32)

    y0, y1, wy = axis(height, new_h)
    x0, x1, wx = axis(width, new_w)
    data = pixels.astype(np.float32)
    top, bottom = data[y0], data[y1]
    wx3 = wx[None, :, None]
    upper = top[:, x0] * (1 - wx3) + top[:, x1] * wx3
    lower = bottom[:, x0] * (1 - wx3) + bottom[:, x1] * wx3
    out = upper * (1 - wy[:, None, None]) + lower * wy[:, None, None]
    resized: np.ndarray = np.clip(np.rint(out), 0, 255).astype(np.uint8)
    return resized


def _letterbox(image: bytes, size: int) -> tuple[np.ndarray, float, float, float, int, int]:
    """RGB 0-1 CHW array padded to ``size`` square, plus scale, pads and upright size.

    The same steps as Ultralytics' ``LetterBox`` for a fixed-size model: scale to fit,
    round the new size, resize bilinearly, and pad with grey, the odd pixel going to
    the right and bottom."""
    pixels = open_upright(image)
    height, width = pixels.shape[:2]
    scale = min(size / width, size / height)
    new_w, new_h = max(1, round(width * scale)), max(1, round(height * scale))
    resized = resize_linear(pixels, new_w, new_h)
    half_w, half_h = (size - new_w) / 2, (size - new_h) / 2
    left, top = round(half_w - 0.1), round(half_h - 0.1)
    canvas = np.full((size, size, 3), 114, dtype=np.uint8)
    canvas[top : top + new_h, left : left + new_w] = resized
    array = canvas.astype(np.float32).transpose(2, 0, 1)[None] / 255.0
    return array, scale, left, top, width, height


def _iou(box: np.ndarray, others: np.ndarray) -> np.ndarray:
    x1 = np.maximum(box[0], others[:, 0])
    y1 = np.maximum(box[1], others[:, 1])
    x2 = np.minimum(box[2], others[:, 2])
    y2 = np.minimum(box[3], others[:, 3])
    inter = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
    area = (box[2] - box[0]) * (box[3] - box[1])
    areas = (others[:, 2] - others[:, 0]) * (others[:, 3] - others[:, 1])
    return np.asarray(inter / np.maximum(area + areas - inter, 1e-9))


def decode_yolo(
    output: np.ndarray,
    names: list[str],
    *,
    scale: float,
    pad_x: float,
    pad_y: float,
    width: int,
    height: int,
    min_confidence: float,
    iou: float = 0.7,
    max_detections: int = 50,
) -> list[Detection]:
    """Turn a YOLO ``1 x (4 + classes) x N`` output into detections, with per-class NMS.

    ``iou`` 0.7 and a score strictly above ``min_confidence`` are Ultralytics' defaults."""
    rows = np.asarray(output)[0].T  # N x (4 + classes)
    if rows.shape[1] != 4 + len(names):
        raise PhotoAIUnavailable(
            f"Model output has {rows.shape[1] - 4} classes but {len(names)} names"
        )
    scores = rows[:, 4:]
    classes = scores.argmax(axis=1)
    confidence = scores[np.arange(len(rows)), classes]
    keep = confidence > min_confidence
    rows, classes, confidence = rows[keep], classes[keep], confidence[keep]
    cx, cy, w, h = rows[:, 0], rows[:, 1], rows[:, 2], rows[:, 3]
    boxes = np.stack([cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2], axis=1)
    boxes[:, [0, 2]] = (boxes[:, [0, 2]] - pad_x) / scale / width
    boxes[:, [1, 3]] = (boxes[:, [1, 3]] - pad_y) / scale / height
    boxes = np.clip(boxes, 0.0, 1.0)
    found: list[Detection] = []
    for cls in np.unique(classes):
        mask = np.where(classes == cls)[0]
        order = mask[np.argsort(-confidence[mask])]
        while order.size:
            best, order = order[0], order[1:]
            found.append(
                Detection(
                    names[int(cls)],
                    float(confidence[best]),
                    (
                        float(boxes[best, 0]),
                        float(boxes[best, 1]),
                        float(boxes[best, 2]),
                        float(boxes[best, 3]),
                    ),
                )
            )
            if order.size:
                order = order[_iou(boxes[best], boxes[order]) < iou]
    found.sort(key=lambda d: -d.confidence)
    return found[:max_detections]


#: The threshold when neither the environment nor the model's ``.json`` sets one.
DEFAULT_MIN_CONFIDENCE = 0.25


def _sidecar(path: Path) -> dict[str, Any]:
    sidecar = path.with_suffix(".json")
    info = json.loads(sidecar.read_text(encoding="utf-8")) if sidecar.exists() else {}
    return info if isinstance(info, dict) else {}


def min_confidence_for(path: Path) -> tuple[float, str]:
    """The score threshold and where it came from: ``environment``, ``model`` or
    ``default``. A ``PHOTO_AI_MIN_CONFIDENCE`` that is set wins; then the model's
    ``recommended_min_confidence``; then 0.25."""
    if settings.photo_ai_min_confidence is not None:
        return float(settings.photo_ai_min_confidence), "environment"
    recommended = _sidecar(path).get("recommended_min_confidence")
    if recommended is not None:
        try:
            value = float(recommended)
        except (TypeError, ValueError) as exc:
            raise PhotoAIUnavailable(
                f"recommended_min_confidence must be a number, not {recommended!r}"
            ) from exc
        if not 0.0 <= value < 1.0:
            raise PhotoAIUnavailable(
                f"recommended_min_confidence must be from 0 to below 1, not {value}"
            )
        return value, "model"
    return DEFAULT_MIN_CONFIDENCE, "default"


def _names_and_version(path: Path, metadata: dict[str, str]) -> tuple[list[str], str]:
    info = _sidecar(path)
    raw: Any = info.get("names") or metadata.get("names")
    if isinstance(raw, str):  # Ultralytics stores "{0: 'pothole', ...}"
        raw = ast.literal_eval(raw)
    if isinstance(raw, dict):
        raw = [raw[k] for k in sorted(raw, key=int)]
    if not raw:
        raise PhotoAIUnavailable("The model has no class names (metadata or .json)")
    contract = str(info.get("contract_version") or metadata.get("contract_version") or "1.0")
    if contract == "2.0":
        expected = [c.value for c in PHOTO_CLASSES_V2]
        if [str(n).strip().lower() for n in raw] != expected:
            raise PhotoAIUnavailable(
                "A contract 2.0 model's classes must be, in order: " + ", ".join(expected)
            )
    elif contract != "1.0":
        raise PhotoAIUnavailable(f"Unknown photo AI contract version {contract!r}")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
    version = str(info.get("model_version") or metadata.get("version") or path.stem)
    return [str(n) for n in raw], f"{version}+{digest}"


class OnnxYoloDetector:
    """A YOLO detector exported to ONNX, run with onnxruntime on the CPU."""

    def __init__(self, path: str | Path, *, min_confidence: float | None = None) -> None:
        try:
            import onnxruntime as ort  # type: ignore[import-not-found,import-untyped,unused-ignore]
        except ImportError as exc:
            raise PhotoAIUnavailable(
                "onnxruntime is not installed (pip install '.[photo-ai]')"
            ) from exc
        self.path = Path(path)
        if not self.path.is_file():
            raise PhotoAIUnavailable(f"No model file at {self.path}")
        try:
            self.session = ort.InferenceSession(str(self.path), providers=["CPUExecutionProvider"])
        except Exception as exc:  # a broken or wrong file
            raise PhotoAIUnavailable(f"The model failed to load: {exc}") from exc
        meta = self.session.get_modelmeta().custom_metadata_map
        self.names, self.model_version = _names_and_version(self.path, meta)
        shape = self.session.get_inputs()[0].shape
        self.size = int(shape[-1]) if isinstance(shape[-1], int) else 640
        if min_confidence is None:
            self.min_confidence, self.min_confidence_source = min_confidence_for(self.path)
        else:
            self.min_confidence, self.min_confidence_source = min_confidence, "caller"
        self.iou = settings.photo_ai_nms_iou

    def detect(self, image: bytes) -> list[Detection]:
        array, scale, pad_x, pad_y, width, height = _letterbox(image, self.size)
        name = self.session.get_inputs()[0].name
        output = self.session.run(None, {name: array})[0]
        return decode_yolo(
            output,
            self.names,
            scale=scale,
            pad_x=pad_x,
            pad_y=pad_y,
            width=width,
            height=height,
            min_confidence=self.min_confidence,
            iou=self.iou,
        )


@lru_cache(maxsize=1)
def load_detector() -> DetectorStatus:
    """The configured detector, or None and the reason photo AI is off."""
    path = settings.civix_damage_model
    if not path:
        return DetectorStatus(None, "CIVIX_DAMAGE_MODEL is not set")
    try:
        return DetectorStatus(OnnxYoloDetector(path), None)
    except PhotoAIUnavailable as exc:
        return DetectorStatus(None, str(exc))
