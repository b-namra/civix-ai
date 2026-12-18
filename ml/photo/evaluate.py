"""Test-set report for the problem-type model, plus Grad-CAM pictures.

    python ml/photo/evaluate.py

Writes ml/photo/results/baseline_metrics.json (numbers, safe to commit) and,
outside git, the heatmap pictures under <data>/runs/gradcam/.
Test photos are touched only here, never during training.
"""

import argparse
import csv
import json
import random
from collections import defaultdict

import numpy as np
import torch
from common import CLASSES, DATA, HERE
from PIL import Image, ImageDraw
from sklearn.metrics import precision_recall_fscore_support
from torch.utils.data import DataLoader
from train import SIZE, Photos, build_model

THRESHOLD = 0.5
RESULTS = HERE / "results"
BINS = 10


def load_model(device):
    saved = torch.load(DATA / "models" / "best.pt", map_location=device)
    model = build_model().to(device)
    model.load_state_dict(saved["model"])
    return model.eval(), saved["assessed"]


@torch.no_grad()
def predict(model, rows, device):
    loader = DataLoader(Photos(rows, False), 64, num_workers=2)
    probs = []
    for pixels, _ in loader:
        with torch.autocast(device.type):
            probs.append(model(pixels.to(device)).sigmoid().float().cpu())
    return torch.cat(probs).numpy()


def prf(y, p):
    """Precision, recall, F1 of the 'yes' class. None when it cannot be computed."""
    y, p = np.asarray(y), np.asarray(p)
    out = {"n": int(len(y)), "yes": int(y.sum()), "no": int((1 - y).sum())}
    if out["yes"] == 0 or out["no"] == 0:
        # Only one answer present: precision/F1 would be meaningless or misleading.
        out["note"] = "only one of yes/no present"
        out["correct"] = int((y == p).sum())
        return out
    pr, rc, f1, _ = precision_recall_fscore_support(y, p, average="binary", zero_division=0)
    out.update(precision=float(pr), recall=float(rc), f1=float(f1), accuracy=float((y == p).mean()))
    return out


def calibration(y, prob):
    y, prob = np.asarray(y, float), np.asarray(prob)
    edges = np.linspace(0, 1, BINS + 1)
    table, ece = [], 0.0
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (prob >= lo) & ((prob < hi) if hi < 1 else (prob <= hi))
        if m.any():
            gap = abs(prob[m].mean() - y[m].mean())
            ece += m.mean() * gap
            table.append({"bin": f"{lo:.1f}-{hi:.1f}", "n": int(m.sum()),
                          "mean_predicted": float(prob[m].mean()), "actual_yes_rate": float(y[m].mean())})
    return {"ece": float(ece), "brier": float(((prob - y) ** 2).mean()), "bins": table}


def gradcam(model, pixels, class_index, device):
    """Heatmap of where the last convolution layer looked for one class.

    Grad-CAM: weigh each feature map by how much it raises the class score,
    add them up, keep only the positive part."""
    feats, grads = [], []

    def keep(module, inputs, output):
        feats.append(output)
        output.register_hook(grads.append)  # gradient arrives here on backward()

    handle = model.features[-1].register_forward_hook(keep)
    try:
        model.zero_grad()
        score = model(pixels.unsqueeze(0).to(device))[0, class_index]  # full precision here
        score.backward()
    finally:
        handle.remove()
    weights = grads[0].mean(dim=(2, 3), keepdim=True)
    cam = torch.relu((weights * feats[0]).sum(1))[0].detach().cpu().numpy()
    cam = cam / cam.max() if cam.max() > 0 else cam
    return np.array(Image.fromarray((cam * 255).astype(np.uint8)).resize((SIZE, SIZE), Image.BILINEAR)) / 255.0


def heat_colour(v):
    """Blue -> green -> yellow -> red."""
    r = np.clip(1.5 - np.abs(4 * v - 3), 0, 1)
    g = np.clip(1.5 - np.abs(4 * v - 2), 0, 1)
    b = np.clip(1.5 - np.abs(4 * v - 1), 0, 1)
    return np.stack([r, g, b], -1)


def tile(model, row, class_index, prob, device, dataset):
    pixels, _ = dataset[row["_i"]]
    cam = gradcam(model, pixels, class_index, device)
    with Image.open(row["path"]) as im:
        base = np.array(im.convert("RGB").resize((SIZE, SIZE))) / 255.0
    over = (0.55 * base + 0.45 * heat_colour(cam)) * 255
    canvas = Image.new("RGB", (SIZE * 2, SIZE + 28), "white")
    canvas.paste(Image.fromarray((base * 255).astype(np.uint8)), (0, 0))
    canvas.paste(Image.fromarray(over.astype(np.uint8)), (SIZE, 0))
    truth = "yes" if row[CLASSES[class_index]] == "1" else "no"
    ImageDraw.Draw(canvas).text(
        (4, SIZE + 6), f"{row['source']} true={truth} p={prob:.2f}", fill="black")
    return canvas


def sheet(tiles, path, cols=2):
    if not tiles:
        return
    w, h = tiles[0].size
    rows = (len(tiles) + cols - 1) // cols
    out = Image.new("RGB", (w * cols, h * rows), "white")
    for k, t in enumerate(tiles):
        out.paste(t, ((k % cols) * w, (k // cols) * h))
    path.parent.mkdir(parents=True, exist_ok=True)
    out.save(path, quality=88)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", default="test")
    args = parser.parse_args()
    device = torch.device("cuda")
    model, assessed = load_model(device)
    rows = read_manifest_split(args.split)
    for i, r in enumerate(rows):
        r["_i"] = i
    probs = predict(model, rows, device)
    dataset = Photos(rows, False)
    report = {"split": args.split, "threshold": THRESHOLD, "n_photos": len(rows), "classes": {}}
    rng = random.Random(0)
    gdir = DATA / "runs" / "gradcam"

    for c, name in enumerate(CLASSES):
        if not assessed[c]:
            report["classes"][name] = {"assessed": False}
            continue
        idx = [i for i, r in enumerate(rows) if r[name] in ("0", "1")]
        y = np.array([int(rows[i][name]) for i in idx])
        p = probs[idx, c]
        pred = (p >= THRESHOLD).astype(int)
        entry = {"assessed": True, "overall": prf(y, pred), "calibration": calibration(y, p)}

        by_source = defaultdict(list)
        for k, i in enumerate(idx):
            by_source[rows[i]["source"]].append(k)
        entry["by_source"] = {s: prf(y[ks], pred[ks]) for s, ks in sorted(by_source.items())}
        # Reference: a "model" that looks only at the source and never at the photo.
        # If our F1 is close to this, the model may just be recognising the source.
        majority = {s: int(round(y[ks].mean())) for s, ks in by_source.items()}
        src_pred = np.array([majority[rows[i]["source"]] for i in idx])
        entry["source_only_baseline"] = prf(y, src_pred)
        entry["source_only_rule"] = {s: ("yes" if v else "no") for s, v in majority.items()}
        # Mean score by source and truth: does the model's score follow the source?
        entry["mean_probability"] = {
            f"{s}/{'yes' if t else 'no'}": float(p[[k for k in ks if y[k] == t]].mean())
            for s, ks in sorted(by_source.items()) for t in (0, 1) if any(y[k] == t for k in ks)
        }

        wrong = np.where(pred != y)[0]
        # Worst mistakes: wrong and far from the line, i.e. confidently wrong.
        order = sorted(wrong, key=lambda k: -abs(p[k] - y[k]))
        entry["worst_mistakes"] = [
            {"file": rows[idx[k]]["path"].split("cache\\images\\")[-1], "source": rows[idx[k]]["source"],
             "truth": "yes" if y[k] else "no", "p_yes": round(float(p[k]), 3)} for k in order[:10]]
        entry["n_wrong"] = int(len(wrong))

        right = list(np.where(pred == y)[0])
        pick_right = rng.sample(right, min(10, len(right)))  # random, not hand-picked
        pick_wrong = order[:10]  # the worst ones, not the easiest to explain
        for label, picks in (("right", pick_right), ("wrong", pick_wrong)):
            tiles = [tile(model, rows[idx[k]], c, float(p[k]), device, dataset) for k in picks]
            sheet(tiles, gdir / f"{name}_{label}.jpg")
        entry["gradcam_pictures"] = {"right": f"{name}_right.jpg", "wrong": f"{name}_wrong.jpg",
                                     "n_right_shown": len(pick_right), "n_wrong_shown": len(pick_wrong)}
        report["classes"][name] = entry

    RESULTS.mkdir(exist_ok=True)
    out = RESULTS / f"baseline_metrics_{args.split}.json"
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"wrote {out}")


def read_manifest_split(split):
    from common import MANIFEST

    with MANIFEST.open(newline="", encoding="utf-8") as f:
        return [r for r in csv.DictReader(f) if r["split"] == split]


if __name__ == "__main__":
    main()
