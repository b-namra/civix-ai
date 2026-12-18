"""Predict problem types for one photo, in the shape of contract.json.

    python ml/photo/predict.py photo.jpg [--model-dir DIR]

Needs only onnxruntime, numpy and pillow (no PyTorch).
"""

import argparse
import json
import os
from pathlib import Path

import numpy as np
import onnxruntime as ort
from PIL import Image, ImageOps

CONTRACT_VERSION = "1.0.0"
PROBLEMS = ["waterlogging", "road_damage", "garbage", "construction", "fallen_tree"]
MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)
NOT_ASSESSED = {"assessed": False, "detected": False, "confidence": None}
UNSURE = {"assessed": False, "value": "unsure", "confidence": None}


def default_model_dir():
    return Path(os.environ.get("CIVIX_PHOTO_DATA", r"D:\civix-photo-data")) / "models"


def load_photo(path, size):
    """Same steps as validation in train.py: upright, RGB, squash to size x size, normalise."""
    image = ImageOps.exif_transpose(Image.open(path)).convert("RGB").resize((size, size), Image.BILINEAR)
    pixels = (np.asarray(image, dtype=np.float32) / 255.0 - MEAN) / STD
    return pixels.transpose(2, 0, 1)[None]


def to_contract(probs, meta):
    problems = {}
    for name in PROBLEMS:
        i = meta["classes"].index(name)
        if meta["assessed"][i]:
            p = float(probs[i])
            problems[name] = {"assessed": True, "detected": p >= meta["threshold"], "confidence": round(p, 4)}
        else:
            problems[name] = dict(NOT_ASSESSED)
    # The model has never seen an ordinary street with no problem, so it cannot
    # honestly say "none". Left unassessed until such photos are in the training set.
    problems["none"] = dict(NOT_ASSESSED)
    return {
        "contract_version": CONTRACT_VERSION,
        "model_version": meta["model_version"],
        "problem_types": problems,
        "water_depth": dict(UNSURE),
        "passability": {mode: dict(UNSURE) for mode in ("foot", "motorbike", "car", "bus")},
    }


def predict(photo, model_dir=None):
    model_dir = Path(model_dir) if model_dir else default_model_dir()
    meta = json.loads((model_dir / "problem_types.json").read_text(encoding="utf-8"))
    session = ort.InferenceSession(str(model_dir / "problem_types.onnx"), providers=["CPUExecutionProvider"])
    probs = session.run(None, {"photo": load_photo(photo, meta["input_size"])})[0][0]
    return to_contract(probs, meta)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("photo")
    parser.add_argument("--model-dir")
    args = parser.parse_args()
    print(json.dumps(predict(args.photo, args.model_dir), indent=2))
