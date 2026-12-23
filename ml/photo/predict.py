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

CONTRACT_VERSION = "2.0.0"
PROBLEMS = ["road_damage", "garbage", "illegal_dumping", "waterlogging", "obstruction"]  # "other" is derived
MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)
NOT_ASSESSED = {"assessed": False, "detected": False, "confidence": None}
UNSURE = {"assessed": False, "value": "unsure", "confidence": None}


def default_model_dir():
    root = os.environ.get("CIVIX_PHOTO_DATA")
    if not root:
        raise SystemExit("set CIVIX_PHOTO_DATA to your data folder, or pass --model-dir")
    return Path(root) / "models"


def load_photo(path, size):
    """Same steps as validation in train.py: upright, RGB, squash to size x size, normalise."""
    image = ImageOps.exif_transpose(Image.open(path)).convert("RGB").resize((size, size), Image.BILINEAR)
    pixels = (np.asarray(image, dtype=np.float32) / 255.0 - MEAN) / STD
    return pixels.transpose(2, 0, 1)[None]


def to_contract(probs, meta):
    problems = {}
    for name in PROBLEMS:
        # A category the model does not have (an older model) is simply not assessed.
        i = meta["classes"].index(name) if name in meta["classes"] else None
        if i is not None and meta["assessed"][i]:
            p = float(probs[i])
            problems[name] = {"assessed": True, "detected": p >= meta["threshold"], "confidence": round(p, 4)}
        else:
            problems[name] = dict(NOT_ASSESSED)
    # "other" = none of the five. It can only be said when ALL five are assessed; otherwise an unassessed
    # problem could be there. Confidence = 1 - the highest problem confidence (a simple, stated rule).
    if all(problems[n]["assessed"] for n in PROBLEMS):
        top = max(problems[n]["confidence"] for n in PROBLEMS)
        problems["other"] = {"assessed": True, "detected": not any(problems[n]["detected"] for n in PROBLEMS),
                             "confidence": round(1 - top, 4)}
    else:
        problems["other"] = dict(NOT_ASSESSED)
    return {
        "contract_version": CONTRACT_VERSION,
        "model_version": meta["model_version"],
        "problem_types": problems,
        "water_depth": dict(UNSURE),
        "passability": {mode: dict(UNSURE) for mode in ("foot", "motorbike", "car", "bus")},
    }


def predict(photo, model_dir=None, model_name="photo_category"):
    model_dir = Path(model_dir) if model_dir else default_model_dir()
    meta = json.loads((model_dir / f"{model_name}.json").read_text(encoding="utf-8"))
    session = ort.InferenceSession(str(model_dir / f"{model_name}.onnx"), providers=["CPUExecutionProvider"])
    probs = session.run(None, {"photo": load_photo(photo, meta["input_size"])})[0][0]
    return to_contract(probs, meta)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("photo")
    parser.add_argument("--model-dir")
    parser.add_argument("--model-name", default="photo_category", help="file name without extension; the old baseline is problem_types")
    args = parser.parse_args()
    print(json.dumps(predict(args.photo, args.model_dir, args.model_name), indent=2))
