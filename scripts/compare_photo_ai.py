#!/usr/bin/env python3
"""Compare the app's detector with Ultralytics on a folder of photos, step by step.

It runs the same ONNX file through Ultralytics and through the app's pre-processing,
first as it was before (no EXIF rotation, Pillow's resize, IoU 0.5), then with one
change added at a time, and says which change brings back each box Ultralytics found::

    pip install ultralytics onnxruntime pillow numpy
    python scripts/compare_photo_ai.py --model best.onnx --photos path/to/photos

Give Ultralytics the same ``.onnx`` file, not the ``.pt``: with a ``.pt`` it pads
each photo only to a multiple of 32 (a rectangle), which a fixed-size export can't
do, so some boxes differ for that reason alone. Photos and results stay on this
computer; nothing is uploaded.
"""

from __future__ import annotations

import argparse
import io
import sys
from collections.abc import Callable
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.photoai import detector as current  # noqa: E402

Box = tuple[str, tuple[float, float, float, float]]
STEPS = ["before", "+ EXIF rotation", "+ OpenCV-style resize", "+ IoU 0.7 (now)"]


def _old_letterbox(image: bytes, size: int, *, exif: bool) -> tuple[np.ndarray, ...]:
    """The pre-processing before this change: Pillow's default resize, optional EXIF."""
    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(image)) as opened:
        rgb = (ImageOps.exif_transpose(opened) if exif else opened).convert("RGB")
        width, height = rgb.size
        scale = min(size / width, size / height)
        new_w, new_h = max(1, round(width * scale)), max(1, round(height * scale))
        resized = rgb.resize((new_w, new_h))
    canvas = Image.new("RGB", (size, size), (114, 114, 114))
    pad_x, pad_y = int((size - new_w) / 2), int((size - new_h) / 2)
    canvas.paste(resized, (pad_x, pad_y))
    array = np.asarray(canvas, dtype=np.float32).transpose(2, 0, 1)[None] / 255.0
    return array, scale, pad_x, pad_y, width, height


def _steps(size: int) -> list[tuple[Callable[[bytes], tuple[np.ndarray, ...]], float]]:
    return [
        (lambda b: _old_letterbox(b, size, exif=False), 0.5),
        (lambda b: _old_letterbox(b, size, exif=True), 0.5),
        (lambda b: current._letterbox(b, size), 0.5),
        (lambda b: current._letterbox(b, size), 0.7),
    ]


def _iou(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def _matched(reference: list[Box], found: list[Box], threshold: float) -> list[bool]:
    """For each reference box, whether a found box of the same class covers it."""
    free = list(found)
    out = []
    for label, box in reference:
        best = max(
            (i for i, (other, _) in enumerate(free) if other == label),
            key=lambda i: _iou(box, free[i][1]),
            default=None,
        )
        if best is not None and _iou(box, free[best][1]) >= threshold:
            free.pop(best)
            out.append(True)
        else:
            out.append(False)
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--model", required=True, type=Path, help="the .onnx export")
    parser.add_argument("--photos", required=True, type=Path, help="a folder of photos")
    parser.add_argument("--conf", type=float, default=0.25)
    parser.add_argument("--match-iou", type=float, default=0.5, help="IoU for a box to match")
    args = parser.parse_args()
    from ultralytics import YOLO  # type: ignore[import-not-found]

    detector = current.OnnxYoloDetector(args.model, min_confidence=args.conf)
    reference_model = YOLO(str(args.model), task="detect")
    photos = sorted(
        p for p in args.photos.iterdir() if p.suffix.lower() in {".jpg", ".jpeg", ".png"}
    )
    totals = [0] * len(STEPS)
    reference_total = 0
    recovered_by = [0] * len(STEPS)
    input_name = detector.session.get_inputs()[0].name
    for photo in photos:
        result = reference_model.predict(
            str(photo), imgsz=detector.size, conf=args.conf, iou=0.7, verbose=False
        )[0]
        reference: list[Box] = [
            (result.names[int(c)], tuple(float(v) for v in xyxy))
            for c, xyxy in zip(result.boxes.cls, result.boxes.xyxyn, strict=True)
        ]
        reference_total += len(reference)
        data = photo.read_bytes()
        first_match: list[int | None] = [None] * len(reference)
        for step, (letterbox, iou) in enumerate(_steps(detector.size)):
            array, scale, pad_x, pad_y, width, height = letterbox(data)
            output = detector.session.run(None, {input_name: array})[0]
            found = current.decode_yolo(
                output,
                detector.names,
                scale=scale,
                pad_x=pad_x,
                pad_y=pad_y,
                width=width,
                height=height,
                min_confidence=args.conf,
                iou=iou,
            )
            hits = _matched(reference, [(d.label, d.box) for d in found], args.match_iou)
            totals[step] += sum(hits)
            for i, hit in enumerate(hits):
                if hit and first_match[i] is None:
                    first_match[i] = step
        for step in first_match:
            if step is not None:
                recovered_by[step] += 1
    print(f"{len(photos)} photos, {reference_total} boxes from Ultralytics")
    for step, name in enumerate(STEPS):
        gained = f"  ({recovered_by[step]} boxes first matched here)" if step else ""
        print(f"{name:24} {totals[step]:4} of {reference_total} match{gained}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
