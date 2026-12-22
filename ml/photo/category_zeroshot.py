"""Zero-shot baseline for the photo category model: CLIP, no training, just words.

    python ml/photo/category_zeroshot.py predict --image photo.jpg
    python ml/photo/category_zeroshot.py eval --labels labels.csv --images <dir> [--out results/x.json]

How it works (viva version): CLIP puts photos and sentences in the same space. For each category we
write a few sentences ("a photo of a pothole in a road"), embed them, and give the photo the category
whose sentences are closest. No Kathmandu photo is used to tune anything here, so the score is the
"free" baseline the trained DINOv2 head has to beat.

Honest limits: the sentences are my own wording and were NOT tuned on any labelled photo.
'garbage' and 'illegal_dumping' differ by degree (a little litter vs a dumped pile), which words
capture poorly: expect these two to be confused. The photo is squashed to 224x224 (no centre crop)
so nothing at the edge of a wide street scene is cut away.

The model is loaded by name from the Hugging Face cache (HF_HOME). Nothing is downloaded by this file
unless the cache is empty; run with HF_HUB_OFFLINE=1 to make sure.
"""

import argparse
import json
from pathlib import Path

import numpy as np

from category_common import ALL_LABELS, CATEGORIES, OTHER, assessable, per_class

MODEL = "openai/clip-vit-base-patch32"
MEAN = np.array([0.48145466, 0.4578275, 0.40821073], dtype=np.float32)
STD = np.array([0.26862954, 0.26130258, 0.27577711], dtype=np.float32)

PROMPTS = {
    "road_damage": ["a photo of a pothole in a road", "a photo of a cracked and broken road surface",
                    "a photo of damaged asphalt with holes"],
    "garbage": ["a photo of garbage lying on a street", "a photo of litter and rubbish beside a road",
                "a photo of scattered plastic waste"],
    "illegal_dumping": ["a photo of a large pile of dumped waste", "a photo of illegally dumped construction debris",
                        "a photo of heaps of rubbish sacks dumped at the roadside"],
    "waterlogging": ["a photo of a flooded street with standing water", "a photo of a road covered in muddy water",
                     "a photo of a waterlogged road after rain"],
    "obstruction": ["a photo of a fallen tree blocking a road", "a photo of a road blocked by an obstacle",
                         "a photo of a street blocked by debris or a barrier",
                         "a photo of a pile of gravel, bricks or construction material on a road"],
    "other": ["a photo of a normal clear street", "a photo of a building", "a photo of a person or a vehicle",
              "a photo of a landscape"],
}


def load_clip(name=MODEL):
    from transformers import CLIPModel, CLIPTokenizer

    return CLIPModel.from_pretrained(name).eval(), CLIPTokenizer.from_pretrained(name)


def _features(out):
    # transformers 4 returns a tensor, newer versions may return an output object
    return out if hasattr(out, "norm") else out.pooler_output


def text_embeddings(model, tokenizer, prompts=PROMPTS):
    """One unit vector per category: the average of its sentences."""
    import torch

    vecs = []
    for label in ALL_LABELS:
        tok = tokenizer(prompts[label], padding=True, return_tensors="pt")
        with torch.no_grad():
            e = _features(model.get_text_features(**tok))
        e = e / e.norm(dim=-1, keepdim=True)
        m = e.mean(0)
        vecs.append(m / m.norm())
    return torch.stack(vecs)


def load_pixels(path, size=224):
    from common import open_upright
    from PIL import Image

    img = open_upright(path).resize((size, size), Image.Resampling.BICUBIC)
    return ((np.asarray(img, dtype=np.float32) / 255.0 - MEAN) / STD).transpose(2, 0, 1)


def classify(paths, model, tokenizer, batch=16):
    """-> list of {category: probability}. Softmax over the six labels (one best answer per photo)."""
    import torch

    text = text_embeddings(model, tokenizer)
    scale = float(model.logit_scale.detach().exp())
    out = []
    for i in range(0, len(paths), batch):
        x = torch.from_numpy(np.stack([load_pixels(p) for p in paths[i:i + batch]]))
        with torch.no_grad():
            e = _features(model.get_image_features(pixel_values=x))
            e = e / e.norm(dim=-1, keepdim=True)
            p = (scale * e @ text.T).softmax(-1)
        out += [dict(zip(ALL_LABELS, row.tolist())) for row in p]
    return out


def evaluate(rows, probs):
    """Top-1 answer. A category counts as detected when it is the top label. 'other' = nothing detected.
    A photo with two true categories is a hit for either; the one it misses is a miss for that class."""
    truth = [r["labels"] for r in rows]
    pred = [set() if max(p, key=p.get) == OTHER else {max(p, key=p.get)} for p in probs]
    stats = per_class(truth, pred)
    ok = [c for c in assessable(truth)]
    macro = sum(stats[c]["f1"] for c in ok) / len(ok) if ok else None
    top1 = float(np.mean([(not t and not p) or bool(t & p) for t, p in zip(truth, pred)])) if rows else None
    return {"photos": len(rows), "top1_hit_rate": top1, "macro_f1_assessable": macro,
            "assessable_classes": ok, "per_class": stats}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("predict")
    p.add_argument("--image", required=True)
    e = sub.add_parser("eval")
    e.add_argument("--labels", required=True)
    e.add_argument("--images", required=True)
    e.add_argument("--out")
    args = ap.parse_args()
    model, tok = load_clip()
    if args.cmd == "predict":
        print(json.dumps(classify([args.image], model, tok)[0], indent=2))
        return
    rows, _ = _read_flat(args.labels, args.images)
    probs = classify([r["path"] for r in rows], model, tok)
    res = evaluate(rows, probs)
    res["model"] = MODEL
    res["note"] = "zero-shot, prompts not tuned on any labelled photo; no Kathmandu training"
    text = json.dumps(res, indent=2)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    print(text)


def _read_flat(labels_csv, images_dir):
    """Zero-shot needs no block: a labels CSV with just file,labels is enough."""
    import csv

    from category_common import parse_labels

    with open(labels_csv, newline="", encoding="utf-8") as f:
        rows = [{"file": r["file"], "labels": parse_labels(r.get("labels")), "path": Path(images_dir) / r["file"]}
                for r in csv.DictReader(f)]
    return rows, []


if __name__ == "__main__":
    main()
