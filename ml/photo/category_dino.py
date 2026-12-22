"""Photo category classifier, model 1: frozen DINOv2 ViT-S/14 features + a small head.

    python ml/photo/category_dino.py train  --labels labels.csv --manifest phone_manifest.csv --images <dir> --name v1
    python ml/photo/category_dino.py export --name v1

Why this design (viva version):
  * DINOv2 was trained on 142 million photos without labels, so its features already separate scenes.
    We keep it FROZEN and train only a linear layer (768 numbers in, one score per category out). With a few
    hundred phone photos this is hard to overfit; fine-tuning the whole network would be easy to overfit.
  * The head is multi-label (one sigmoid per category): one photo can show garbage AND waterlogging.
  * Splits are by BLOCK (street area), the same seeded rule as the road-damage model, so a street is
    never in train and test, and the test measures unseen streets.
  * A category with fewer than MIN_TRAIN_POSITIVES training photos is NOT trained and stays
    assessed=false: the app must not read its output.
  * The cut-off is chosen on VAL only. Test is scored once.
  * SOURCE-ONLY BASELINE: a model that sees only boring facts about the file (which source, image size,
    file size, average colour) is trained and scored the same way. If the real model's 95% interval does not
    sit above it, the model has not shown it reads the problem, and `export` refuses.
Nothing here trains by itself: `train` runs only when you call it, and it needs your labelled photos.
"""

import argparse
import json
import os
from pathlib import Path

import numpy as np

from category_common import (CATEGORIES, MIN_TRAIN_POSITIVES, assessable, assign_splits, bootstrap_macro_f1,
                             check_no_leak, choose_threshold, macro_f1, per_class, predict_sets, read_rows)
from common import DATA, open_upright
from finetune_kathmandu import PHONE

BACKBONE = "facebook/dinov2-small"  # ViT-S/14, 84 MiB, Apache-2.0; loaded by name from the HF cache
SIZE = 224  # 16 x 16 patches of 14 px
MEAN, STD = [0.485, 0.456, 0.406], [0.229, 0.224, 0.225]
OUT = DATA / "category"


def load_backbone(name=BACKBONE):
    from transformers import AutoModel

    return AutoModel.from_pretrained(name).eval()


def load_pixels(path):
    from PIL import Image

    img = open_upright(path).resize((SIZE, SIZE), Image.Resampling.BICUBIC)
    return ((np.asarray(img, dtype=np.float32) / 255.0 - np.array(MEAN, np.float32)) / np.array(STD, np.float32)).transpose(2, 0, 1)


def pool(hidden):
    """Photo feature = [class token, average of the patch tokens]: 2 x 384 = 768 numbers."""
    return hidden[:, 0], hidden[:, 1:].mean(1)


def extract(paths, backbone, batch=16):
    """Frozen features, (n, 2*hidden) float32."""
    import torch

    feats = []
    for i in range(0, len(paths), batch):
        x = torch.from_numpy(np.stack([load_pixels(p) for p in paths[i:i + batch]]))
        with torch.no_grad():
            cls, avg = pool(backbone(pixel_values=x).last_hidden_state)
        feats.append(torch.cat([cls, avg], 1).numpy())
    return np.concatenate(feats) if feats else np.zeros((0, 0), np.float32)


def file_facts(path, source, sources):
    """What the SOURCE-ONLY baseline sees: source one-hot, width, height, file size, mean R/G/B. No content."""
    from PIL import Image

    with Image.open(path) as im:
        w, h = im.size
        mean = np.asarray(im.convert("RGB").resize((16, 16)), dtype=np.float32).mean((0, 1)) / 255.0
    return [*(float(source == s) for s in sources), w / 1000, h / 1000, Path(path).stat().st_size / 1e6, *mean]


def train_head(x, y, steps=400, lr=0.01, weight_decay=1e-3, seed=0):
    """Linear head, one sigmoid per category, full-batch AdamW. Features are standardised with train stats."""
    import torch

    torch.manual_seed(seed)
    mu, sd = x.mean(0), x.std(0) + 1e-6
    xt = torch.from_numpy((x - mu) / sd).float()
    yt = torch.from_numpy(y).float()
    head = torch.nn.Linear(xt.shape[1], yt.shape[1])
    opt = torch.optim.AdamW(head.parameters(), lr=lr, weight_decay=weight_decay)
    pos = yt.sum(0).clamp(min=1)
    weight = ((len(yt) - pos) / pos).clamp(max=10.0)  # rare categories count more
    loss_fn = torch.nn.BCEWithLogitsLoss(pos_weight=weight)
    for _ in range(steps):
        opt.zero_grad()
        loss_fn(head(xt), yt).backward()
        opt.step()
    return {"weight": head.weight.detach().numpy(), "bias": head.bias.detach().numpy(), "mu": mu, "sd": sd}


def head_probs(head, x):
    z = ((x - head["mu"]) / head["sd"]) @ head["weight"].T + head["bias"]
    return 1 / (1 + np.exp(-z))


def targets(rows, classes):
    return np.array([[float(c in r["labels"]) for c in classes] for r in rows], np.float32)


def as_dicts(p, classes):
    return [dict(zip(classes, row)) for row in p]


def fit_and_score(feats, rows, classes, label):
    """Train on train, cut-off on val, score test once. Returns metrics dict + the head and threshold."""
    split = {s: [i for i, r in enumerate(rows) if r["split"] == s] for s in ("train", "val", "test")}
    head = train_head(feats[split["train"]], targets([rows[i] for i in split["train"]], classes))
    probs = {s: as_dicts(head_probs(head, feats[idx]), classes) for s, idx in split.items()}
    truth = {s: [rows[i]["labels"] for i in idx] for s, idx in split.items()}
    thr = choose_threshold(truth["val"], probs["val"], classes) if classes else 0.5
    pred = predict_sets(probs["test"], thr, classes)
    ok = [c for c in assessable(truth["test"], classes)]
    groups = [rows[i]["block"] for i in split["test"]]
    return {"name": label, "threshold": thr, "test_photos": len(split["test"]), "assessable_classes": ok,
            "macro_f1": macro_f1(truth["test"], pred, ok) if ok else None,
            "macro_f1_ci95_by_block": bootstrap_macro_f1(truth["test"], pred, groups, ok),
            "per_class": per_class(truth["test"], pred, classes)}, head, thr


def verdict(model_res, baseline_res):
    """Valid only if the model's 95% interval lies ABOVE the source-only baseline's score."""
    if model_res["macro_f1"] is None or model_res["macro_f1_ci95_by_block"] is None:
        return {"valid": False, "reason": "no category has enough test photos to assess"}
    lo = model_res["macro_f1_ci95_by_block"][0]
    base = baseline_res["macro_f1"] or 0.0
    return {"valid": bool(lo > base), "model_lower_95": lo, "source_only_baseline": base,
            "reason": "model clearly above the source-only baseline" if lo > base else
            "the source-only baseline matches the model: the score cannot be trusted as reading the problem"}


def cmd_train(args, backbone=None):
    rows, problems = read_rows(args.labels, args.manifest, args.images)
    if problems:
        raise SystemExit(f"{len(problems)} labelled photos have no block (not in the manifest): {problems[:5]}")
    assign_splits(rows)
    warnings = check_no_leak(rows)
    split_n = {s: sum(r["split"] == s for r in rows) for s in ("train", "val", "test")}
    if min(split_n.values()) == 0:
        raise SystemExit(f"a split is empty ({split_n}): needs photos from more street blocks")
    train_rows = [r for r in rows if r["split"] == "train"]
    classes = [c for c in CATEGORIES if sum(c in r["labels"] for r in train_rows) >= MIN_TRAIN_POSITIVES]
    skipped = [c for c in CATEGORIES if c not in classes]
    if not classes:
        raise SystemExit(f"no category has {MIN_TRAIN_POSITIVES}+ training photos: take more photos")
    backbone = backbone or load_backbone(args.backbone)
    feats = extract([r["path"] for r in rows], backbone)
    sources = sorted({r["source"] for r in train_rows})
    facts = np.array([file_facts(r["path"], r["source"], sources) for r in rows], np.float32)
    model_res, head, thr = fit_and_score(feats, rows, classes, "dinov2-vits14 frozen + linear head")
    base_res, _, _ = fit_and_score(facts, rows, classes, "source-only (file facts, no content)")
    result = {"split_photos": split_n, "trained_classes": classes, "not_trained_assessed_false": skipped,
              "warnings": warnings, "model": model_res, "source_only_baseline": base_res,
              "check": verdict(model_res, base_res), "backbone": args.backbone,
              "note": "head trained on train; cut-off chosen on val; test scored once"}
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    np.savez(out / f"category_{args.name}_head.npz", weight=head["weight"], bias=head["bias"], mu=head["mu"],
             sd=head["sd"], classes=np.array(classes), threshold=np.array(thr))
    (out / f"category_{args.name}_metrics.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps({k: result[k] for k in ("split_photos", "trained_classes", "not_trained_assessed_false", "check")}, indent=2))
    return result


def export_onnx(head_npz, metrics, out_dir, backbone=None, require_valid=True, model_version="category-dinov2s-0.1"):
    """ONNX with ONE input 'photo' (N,3,224,224, ImageNet-normalised) and ONE output 'probabilities'
    (N,5) in CATEGORIES order, already 0-1. Untrained categories output 0 and are listed as assessed=false
    in the .json beside it. Same file pair layout as the damage model (problem_types.onnx/.json)."""
    import torch

    if require_valid and not metrics["check"]["valid"]:
        raise SystemExit("not exporting: " + metrics["check"]["reason"])
    with np.load(head_npz) as f:
        z = {k: f[k] for k in f.files}
    classes = [str(c) for c in z["classes"]]
    w = np.zeros((len(CATEGORIES), z["weight"].shape[1]), np.float32)
    b = np.zeros(len(CATEGORIES), np.float32)
    mask = np.zeros(len(CATEGORIES), np.float32)
    for i, c in enumerate(CATEGORIES):
        if c in classes:
            j = classes.index(c)
            w[i], b[i], mask[i] = z["weight"][j], z["bias"][j], 1.0
    backbone = backbone or load_backbone()

    class Net(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.backbone = backbone
            self.register_buffer("mu", torch.from_numpy(z["mu"]).float())
            self.register_buffer("sd", torch.from_numpy(z["sd"]).float())
            self.register_buffer("w", torch.from_numpy(w))
            self.register_buffer("b", torch.from_numpy(b))
            self.register_buffer("mask", torch.from_numpy(mask))

        def forward(self, photo):
            cls, avg = pool(self.backbone(pixel_values=photo).last_hidden_state)
            f = (torch.cat([cls, avg], 1) - self.mu) / self.sd
            return (f @ self.w.T + self.b).sigmoid() * self.mask

    net = Net().eval()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    onnx_path = out_dir / "photo_category.onnx"
    example = torch.randn(2, 3, SIZE, SIZE)
    torch.onnx.export(net, (example,), onnx_path, input_names=["photo"], output_names=["probabilities"],
                      dynamic_axes={"photo": {0: "batch"}, "probabilities": {0: "batch"}}, opset_version=17, dynamo=False)
    import onnxruntime as ort

    with torch.no_grad():
        want = net(example).numpy()
    got = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"]).run(None, {"photo": example.numpy()})[0]
    gap = float(np.abs(want - got).max())
    if gap > 1e-3:
        raise SystemExit(f"ONNX output differs from PyTorch by {gap:.2e}")
    meta = {"model_version": model_version, "classes": CATEGORIES, "assessed": [c in classes for c in CATEGORIES],
            "threshold": float(z["threshold"]), "input_size": SIZE, "mean": MEAN, "std": STD,
            "other": "derived: no category at or above the threshold",
            "source_only_check": metrics["check"]}
    (out_dir / "photo_category.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(f"wrote {onnx_path} ({onnx_path.stat().st_size / 2**20:.1f} MiB); PyTorch/ONNX gap {gap:.2e}")
    return meta, gap


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("train")
    t.add_argument("--labels", required=True)
    t.add_argument("--manifest", default=str(PHONE / "phone_manifest.csv"))
    t.add_argument("--images", required=True)
    t.add_argument("--name", required=True)
    t.add_argument("--backbone", default=BACKBONE)
    t.add_argument("--out-dir", default=str(OUT))
    e = sub.add_parser("export")
    e.add_argument("--name", required=True)
    e.add_argument("--dir", default=str(OUT))
    e.add_argument("--backbone", default=BACKBONE)
    args = ap.parse_args()
    if args.cmd == "train":
        cmd_train(args)
    else:
        d = Path(args.dir)
        metrics = json.loads((d / f"category_{args.name}_metrics.json").read_text(encoding="utf-8"))
        export_onnx(d / f"category_{args.name}_head.npz", metrics, d / "models", load_backbone(args.backbone))


if __name__ == "__main__":
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    main()
