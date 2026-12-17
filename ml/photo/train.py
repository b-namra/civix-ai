"""Fine-tune EfficientNet-B0 on problem types only.

    python ml/photo/train.py --trial-minutes 5     measure speed and memory, save nothing
    python ml/photo/train.py --epochs 15           full training
"""

import argparse
import csv
import subprocess
import time

import numpy as np
import psutil
import torch
from common import CLASSES, DATA, MANIFEST
from PIL import Image
from sklearn.metrics import f1_score
from torch import nn
from torch.utils.data import DataLoader, Dataset
from torchvision import models, transforms

SIZE = 224
MEAN, STD = [0.485, 0.456, 0.406], [0.229, 0.224, 0.225]


class Photos(Dataset):
    def __init__(self, rows, train):
        self.rows = rows
        steps = (
            [
                transforms.RandomResizedCrop(SIZE, scale=(0.6, 1.0)),
                transforms.RandomHorizontalFlip(),
                transforms.ColorJitter(0.3, 0.3, 0.2),
                transforms.RandomApply([transforms.GaussianBlur(5)], p=0.2),
            ]
            if train
            else [transforms.Resize((SIZE, SIZE))]
        )
        self.transform = transforms.Compose(
            [*steps, transforms.ToTensor(), transforms.Normalize(MEAN, STD)]
        )

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, index):
        row = self.rows[index]
        with Image.open(row["path"]) as image:
            pixels = self.transform(image.convert("RGB"))
        # -1 marks "nobody checked": the loss skips it.
        target = torch.tensor([float(row[n]) if row[n] else -1.0 for n in CLASSES])
        return pixels, target


def read_manifest():
    with MANIFEST.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    return {s: [r for r in rows if r["split"] == s] for s in ("train", "val")}


def class_weights(rows):
    """A class is trainable only if the training set has both yes and no examples."""
    weight, assessed = [], []
    for name in CLASSES:
        yes = sum(r[name] == "1" for r in rows)
        no = sum(r[name] == "0" for r in rows)
        assessed.append(yes > 0 and no > 0)
        weight.append(float(np.clip(no / yes, 0.2, 5.0)) if yes and no else 1.0)
    return torch.tensor(weight), assessed


def build_model():
    model = models.efficientnet_b0(weights=models.EfficientNet_B0_Weights.IMAGENET1K_V1)
    model.classifier[1] = nn.Linear(model.classifier[1].in_features, len(CLASSES))
    return model


def masked_loss(logits, target, weight, assessed):
    known = (target >= 0) & assessed
    loss = nn.functional.binary_cross_entropy_with_logits(
        logits, target.clamp(min=0), pos_weight=weight, reduction="none"
    )
    return (loss * known).sum() / known.sum().clamp(min=1)


@torch.no_grad()
def evaluate(model, loader, assessed, device):
    model.eval()
    probs, targets = [], []
    for pixels, target in loader:
        with torch.autocast(device.type):
            probs.append(model(pixels.to(device)).sigmoid().float().cpu())
        targets.append(target)
    probs, targets = torch.cat(probs).numpy(), torch.cat(targets).numpy()
    scores = {}
    for i, name in enumerate(CLASSES):
        known = targets[:, i] >= 0
        if assessed[i] and known.any():
            scores[name] = f1_score(targets[known, i], probs[known, i] >= 0.5, zero_division=0)
    return scores


def memory_use():
    me = psutil.Process()
    ram = sum(p.memory_info().rss for p in [me, *me.children(recursive=True)])
    used = subprocess.run(
        ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
        capture_output=True,
        text=True,
    ).stdout.strip()
    return ram, int(used or 0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--epochs", type=int, default=15)
    parser.add_argument("--batch", type=int, default=64)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--lr", type=float, default=3e-4)
    parser.add_argument("--trial-minutes", type=float, default=0)
    args = parser.parse_args()

    torch.manual_seed(42)
    started = time.time()
    device = torch.device("cuda")  # fail loudly rather than train for days on the CPU
    data = read_manifest()
    weight, assessed = class_weights(data["train"])
    print("trained classes:", [n for n, ok in zip(CLASSES, assessed) if ok])
    print("not assessed:", [n for n, ok in zip(CLASSES, assessed) if not ok])

    workers = {"num_workers": args.workers, "pin_memory": True, "persistent_workers": args.workers > 0}
    train = DataLoader(Photos(data["train"], True), args.batch, shuffle=True, drop_last=True, **workers)
    val = DataLoader(Photos(data["val"], False), args.batch, **workers)

    model = build_model().to(device)
    weight = weight.to(device)
    mask = torch.tensor(assessed, device=device)
    optimiser = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=0.01)
    schedule = torch.optim.lr_scheduler.CosineAnnealingLR(optimiser, args.epochs * len(train))
    scaler = torch.amp.GradScaler(device.type)

    trial = args.trial_minutes * 60
    models_dir = DATA / "models"
    best, steps, peak_ram, peak_gpu, clock = -1.0, 0, 0, 0, None
    warmup = 10  # the first batches include start-up work and would skew the speed

    for epoch in range(1 if trial else args.epochs):
        while True:  # a trial repeats the data until its time is up
            model.train()
            for pixels, target in train:
                pixels = pixels.to(device, non_blocking=True)
                target = target.to(device, non_blocking=True)
                with torch.autocast(device.type):
                    loss = masked_loss(model(pixels), target, weight, mask)
                optimiser.zero_grad(set_to_none=True)
                scaler.scale(loss).backward()
                scaler.step(optimiser)
                scaler.update()
                schedule.step() if not trial else None
                steps += 1
                if steps == warmup:
                    torch.cuda.synchronize()
                    clock = time.time()
                if steps % 25 == 0:
                    ram, gpu = memory_use()
                    peak_ram, peak_gpu = max(peak_ram, ram), max(peak_gpu, gpu)
                    print(f"step {steps} loss {loss.item():.3f}", flush=True)
                if trial and time.time() - started >= trial:
                    break
            if not trial or time.time() - started >= trial:
                break
        if trial:
            break
        scores = evaluate(model, val, assessed, device)
        macro = float(np.mean(list(scores.values())))
        print(f"epoch {epoch + 1}/{args.epochs} val F1 {macro:.3f} {scores}", flush=True)
        if macro > best:
            best = macro
            models_dir.mkdir(parents=True, exist_ok=True)
            torch.save(
                {"model": model.state_dict(), "classes": CLASSES, "assessed": assessed},
                models_dir / "best.pt",
            )

    if not trial:
        print(f"done in {(time.time() - started) / 60:.1f} min, best val F1 {best:.3f}")
        return

    torch.cuda.synchronize()
    speed = (steps - warmup) * args.batch / (time.time() - clock)
    before = time.time()
    evaluate(model, val, assessed, device)
    val_seconds = time.time() - before
    ram, gpu = memory_use()
    epoch_seconds = len(train) * args.batch / speed + val_seconds
    print("\n--- trial result (no model saved, loss is not a result) ---")
    print(f"batch size {args.batch}, workers {args.workers}, steps {steps}")
    print(f"speed: {speed:.0f} photos/s")
    print(f"GPU memory: {torch.cuda.max_memory_allocated() / 2**20:.0f} MiB tensors, "
          f"{torch.cuda.max_memory_reserved() / 2**20:.0f} MiB reserved, "
          f"{max(peak_gpu, gpu)} MiB used on the card (all programs)")
    print(f"RAM used by training processes: {max(peak_ram, ram) / 2**30:.1f} GiB")
    print(f"train photos {len(data['train'])}, val photos {len(data['val'])}")
    print(f"one epoch about {epoch_seconds:.0f} s; {args.epochs} epochs about "
          f"{args.epochs * epoch_seconds / 60:.0f} min")


if __name__ == "__main__":
    main()
