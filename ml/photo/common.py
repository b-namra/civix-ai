"""Shared names, paths and image helpers for the photo model."""

import os
from pathlib import Path

from PIL import Image, ImageOps

# Order matches the model's outputs. "none" is not an output: it is derived.
CLASSES = ["waterlogging", "road_damage", "garbage", "construction", "fallen_tree"]

def data_root():
    """The data folder. There is NO default on purpose: a default would send data to a drive that
    may not exist on another laptop. Set CIVIX_PHOTO_DATA to an empty folder you own."""
    value = os.environ.get("CIVIX_PHOTO_DATA")
    if not value:
        raise SystemExit("CIVIX_PHOTO_DATA is not set. Point it at your data folder, e.g. "
                         "export CIVIX_PHOTO_DATA=/path/to/civix-photo-data (see ml/photo/HANDOVER.md)")
    return Path(value)


DATA = data_root()
RAW = DATA / "raw"
CACHE = DATA / "cache" / "images"
KATHMANDU = DATA / "kathmandu"
MANIFEST = DATA / "manifest.csv"
HERE = Path(__file__).resolve().parent
REVIEW = HERE / "labels" / "assistant_review.csv"

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".heic"}


def open_upright(path):
    """Open a photo as RGB, rotated the way the camera meant it."""
    return ImageOps.exif_transpose(Image.open(path)).convert("RGB")


def dhash(image):
    """64-bit fingerprint that survives resizing and recompression."""
    small = image.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    px = small.tobytes()
    bits = 0
    for row in range(8):
        for col in range(8):
            bits = (bits << 1) | (px[row * 9 + col] > px[row * 9 + col + 1])
    return bits
