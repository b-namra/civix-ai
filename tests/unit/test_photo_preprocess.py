"""Photo pre-processing: EXIF orientation, and the same resize, padding and overlap
settings as Ultralytics, so boxes match ``yolo predict`` and line up with the photo
as people see it."""

from __future__ import annotations

import io
from typing import Any

import numpy as np
import pytest
from PIL import Image

from app.photoai.detector import (
    OnnxYoloDetector,
    _letterbox,
    decode_yolo,
    open_upright,
    resize_linear,
)

#: The upright photo: 400 wide, 300 high, grey, with a red mark near the top left.
W, H = 400, 300
MARK = (40, 30, 120, 90)  # x1, y1, x2, y2 in upright pixels

#: How Pillow turns each EXIF orientation upright, and the step that undoes it, used
#: here to write the photo as a phone stores it.
TO_STORED: dict[int, Image.Transpose | None] = {
    1: None,
    2: Image.Transpose.FLIP_LEFT_RIGHT,
    3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_90,
    7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_270,
}


def _upright() -> Image.Image:
    image = Image.new("RGB", (W, H), (110, 110, 110))
    image.paste((220, 20, 20), MARK)
    return image


def _stored(orientation: int, fmt: str = "JPEG") -> bytes:
    step = TO_STORED[orientation]
    image = _upright() if step is None else _upright().transpose(step)
    exif = Image.Exif()
    exif[0x0112] = orientation
    out = io.BytesIO()
    image.save(out, format=fmt, exif=exif.tobytes(), quality=95)
    return out.getvalue()


def _red_box(pixels: np.ndarray) -> tuple[int, int, int, int]:
    red = (pixels[..., 0] > 160) & (pixels[..., 1] < 90) & (pixels[..., 2] < 90)
    ys, xs = np.where(red)
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


@pytest.mark.parametrize("orientation", sorted(TO_STORED))
def test_every_exif_orientation_is_read_upright(orientation: int) -> None:
    pixels = open_upright(_stored(orientation))
    assert pixels.shape == (H, W, 3)
    box = _red_box(pixels)
    assert all(abs(a - b) <= 2 for a, b in zip(box, MARK, strict=True)), box


class _FindsTheMark:
    """Stands in for the ONNX model: reports the red mark where it is in the input."""

    def __init__(self) -> None:
        self.inputs: list[np.ndarray] = []

    def get_inputs(self) -> list[Any]:
        class Input:
            name = "images"

        return [Input()]

    def run(self, _: Any, feeds: dict[str, np.ndarray]) -> list[np.ndarray]:
        array = feeds["images"]
        self.inputs.append(array)
        pixels = (array[0].transpose(1, 2, 0) * 255).astype(np.uint8)
        x1, y1, x2, y2 = _red_box(pixels)
        row = [(x1 + x2) / 2, (y1 + y2) / 2, x2 - x1, y2 - y1, 0.9]
        return [np.array(row, dtype=np.float32)[:, None][None]]


def _detector(session: Any, size: int = 640) -> OnnxYoloDetector:
    detector = object.__new__(OnnxYoloDetector)
    detector.session = session
    detector.names = ["pothole"]
    detector.size = size
    detector.min_confidence = 0.25
    detector.iou = 0.7
    return detector


@pytest.mark.parametrize("orientation", sorted(TO_STORED))
@pytest.mark.parametrize("fmt", ["JPEG", "PNG"])
def test_boxes_line_up_with_the_photo_as_people_see_it(orientation: int, fmt: str) -> None:
    [found] = _detector(_FindsTheMark()).detect(_stored(orientation, fmt))
    expected = (MARK[0] / W, MARK[1] / H, MARK[2] / W, MARK[3] / H)
    assert all(abs(a - b) < 0.01 for a, b in zip(found.box, expected, strict=True)), found.box


def test_a_photo_without_exif_is_used_as_it_is() -> None:
    out = io.BytesIO()
    _upright().save(out, format="PNG")
    assert _red_box(open_upright(out.getvalue())) == MARK


def test_padding_is_split_as_ultralytics_splits_it() -> None:
    # 401 x 300 into 640: scale 1.596, 640 x 479; the odd row goes to the bottom
    out = io.BytesIO()
    Image.new("RGB", (401, 300), (0, 0, 0)).save(out, format="PNG")
    array, scale, left, top, width, height = _letterbox(out.getvalue(), 640)
    assert (width, height, left, top) == (401, 300, 0, 80)
    assert round(300 * scale) == 479
    column = (array[0, 0, :, 320] * 255).round()
    assert (column[:80] == 114).all() and (column[80:559] == 0).all()
    assert (column[559:] == 114).all()  # 81 rows below


def test_the_resize_is_bilinear_without_anti_aliasing() -> None:
    # Halving a 0, 100, 0, 100 ... stripe gives 50s (OpenCV's INTER_LINEAR), not the
    # wider average Pillow would take.
    stripes = np.zeros((4, 8, 3), dtype=np.uint8)
    stripes[:, 1::2] = 100
    assert (resize_linear(stripes, 4, 2) == 50).all()
    same = np.arange(48, dtype=np.uint8).reshape(4, 4, 3)
    assert resize_linear(same, 4, 4) is same


def test_the_resize_matches_opencv_within_one_level() -> None:
    cv2 = pytest.importorskip("cv2")
    rng = np.random.default_rng(0)
    photo = rng.integers(0, 256, (1001, 777, 3), dtype=np.uint8)
    for size in ((497, 640), (320, 412), (1200, 1545)):
        ours = resize_linear(photo, *size).astype(int)
        theirs = cv2.resize(photo, size, interpolation=cv2.INTER_LINEAR).astype(int)
        assert np.abs(ours - theirs).max() <= 1


def _two_boxes(shift: float) -> np.ndarray:
    rows = [(320.0, 320.0, 100.0, 100.0, 0.9), (320.0 + shift, 320.0, 100.0, 100.0, 0.8)]
    return np.array(rows, dtype=np.float32).T[None]


def test_overlapping_boxes_are_merged_at_ultralytics_iou() -> None:
    def kept(output: np.ndarray, **extra: Any) -> int:
        return len(
            decode_yolo(
                output,
                ["pothole"],
                scale=1.0,
                pad_x=0,
                pad_y=0,
                width=640,
                height=640,
                min_confidence=0.25,
                **extra,
            )
        )

    overlapping = _two_boxes(25.0)  # IoU 0.6: two potholes side by side
    assert kept(overlapping) == 2  # Ultralytics keeps both at 0.7
    assert kept(overlapping, iou=0.5) == 1  # the old setting dropped one
    assert kept(_two_boxes(5.0)) == 1  # IoU 0.9: the same pothole twice


def test_a_score_must_be_above_the_threshold() -> None:
    at = np.array([(320.0, 320.0, 50.0, 50.0, 0.25)], dtype=np.float32).T[None]
    found = decode_yolo(
        at,
        ["pothole"],
        scale=1.0,
        pad_x=0,
        pad_y=0,
        width=640,
        height=640,
        min_confidence=0.25,
    )
    assert found == []
