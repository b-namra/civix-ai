"""Train YOLO11n road-damage detector on RDD2022 (India + Japan + Czech).

    python ml/photo/train_rdd.py --name rdd_base --hours 2          full run, hard time limit
    python ml/photo/train_rdd.py --name trial --fraction 0.05 --epochs 1   speed check
    python ml/photo/train_rdd.py --name rdd_base --resume           continue after an interruption

Everything stays under D:\\civix-photo-data (runs, weights, settings).
A checkpoint (last.pt) is saved after every epoch (save_period=1 also keeps each epoch's file).
"""

import argparse
import json

from common import DATA

RUNS = DATA / "runs" / "yolo"
WEIGHTS = DATA / "models" / "yolo11n.pt"


def keep_awake():
    """Stop Windows sleeping while this process runs (it ends with the process).

    The time limit counts wall-clock time, so a sleeping laptop silently uses it up:
    the first attempt lost 10 hours that way and stopped after 2 epochs."""
    import ctypes
    import sys

    if sys.platform == "win32":
        ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)


MIN_FREE_GB = 1.0


def free_gb():
    import psutil

    return psutil.virtual_memory().available / 2**30


def add_ram_guard(model):
    """Print free RAM each epoch; if it drops under MIN_FREE_GB, finish the current
    epoch's checkpoint and stop cleanly (resume later) instead of crashing."""

    def check(trainer):
        if free_gb() < MIN_FREE_GB and not getattr(trainer, "_ram_stop", False):
            trainer._ram_stop = True
            print(f"\n[ram-guard] free RAM {free_gb():.2f} GB < {MIN_FREE_GB} GB: stopping cleanly "
                  f"after this epoch is saved. Free memory, then rerun with --resume.", flush=True)
            trainer.args.time = 1e-9  # Ultralytics then ends the epoch loop and saves last.pt

    def epoch_end(trainer):
        print(f"[ram] epoch {trainer.epoch + 1}/{trainer.epochs} done, free RAM {free_gb():.2f} GB", flush=True)
        check(trainer)

    trainer_state = {"n": 0}

    def batch_end(trainer):
        trainer_state["n"] += 1
        if trainer_state["n"] % 50 == 0:
            check(trainer)

    model.add_callback("on_train_batch_end", batch_end)
    model.add_callback("on_fit_epoch_end", epoch_end)


def configure():
    from ultralytics import settings

    # Keep Ultralytics off C: and stop it phoning home.
    settings.update({"runs_dir": str(RUNS), "weights_dir": str(DATA / "models"),
                     "datasets_dir": str(DATA / "rdd_yolo"), "sync": False})


def restore_full_checkpoint(weights_dir):
    """After a clean RAM-guard stop Ultralytics calls the run finished and strips last.pt
    (no optimizer, epoch -1), which cannot be resumed. The per-epoch files keep the full state:
    copy the newest one back to last.pt (the stripped file is kept as last_stripped.pt)."""
    import shutil

    import torch

    last = weights_dir / "last.pt"
    if torch.load(last, map_location="cpu", weights_only=False).get("optimizer") is not None:
        return last
    for file in sorted(weights_dir.glob("epoch*.pt"), key=lambda f: int(f.stem[5:]), reverse=True):
        if torch.load(file, map_location="cpu", weights_only=False).get("optimizer") is not None:
            shutil.copy2(last, weights_dir / "last_stripped.pt")
            shutil.copy2(file, last)
            print(f"[resume] last.pt was stripped; restored full state from {file.name}", flush=True)
            return last
    raise SystemExit("No resumable checkpoint found.")


def cap_epochs(last, epochs, workers=None):
    """Make the run stop by epoch count, not by wall-clock time (a backup is kept)."""
    import shutil

    import torch

    backup = last.with_name("last_before_epoch_cap.pt")
    if not backup.exists():
        shutil.copy2(last, backup)
    ckpt = torch.load(last, map_location="cpu", weights_only=False)
    ckpt["train_args"]["time"] = None  # also clears the RAM guard's stop flag if it leaked in
    if epochs:
        ckpt["train_args"]["epochs"] = epochs
    if workers is not None:  # each Windows data worker costs ~1.9 GB of RAM (its own PyTorch + CUDA)
        ckpt["train_args"]["workers"] = workers
    torch.save(ckpt, last)
    print(f"[resume] from epoch {ckpt['epoch'] + 1}; epochs {ckpt['train_args']['epochs']}, no time limit", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True)
    parser.add_argument("--data", default=str(DATA / "rdd_yolo" / "rdd_india_val.yaml"))
    parser.add_argument("--weights", default=str(WEIGHTS))
    parser.add_argument("--hours", type=float, default=2.0, help="hard time limit; the schedule adapts to it")
    parser.add_argument("--epochs", type=int, default=30, help="upper bound; --hours usually ends the run first")
    parser.add_argument("--batch", type=int, default=16)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--fraction", type=float, default=1.0)
    parser.add_argument("--lr0", type=float, default=0.01)
    parser.add_argument("--freeze", type=int, default=0, help="freeze the first N layers (for fine-tuning)")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--epochs-cap", type=int, default=0, help="with --resume: stop at this many epochs, drop the time limit")
    args = parser.parse_args()

    configure()
    keep_awake()
    from ultralytics import YOLO

    RUNS.mkdir(parents=True, exist_ok=True)
    if args.resume:
        last = restore_full_checkpoint(RUNS / args.name / "weights")
        first = free_gb()
        print(f"[ram] free RAM at start: {first:.2f} GB", flush=True)
        if first < MIN_FREE_GB:
            raise SystemExit(f"Only {first:.2f} GB RAM free (need {MIN_FREE_GB}). Close programs and rerun.")
        cap_epochs(last, args.epochs_cap or None, args.workers)
        model = YOLO(str(last))
        add_ram_guard(model)
        model.train(resume=True)
        return
    model = YOLO(args.weights if WEIGHTS.exists() or args.weights != str(WEIGHTS) else "yolo11n.pt")
    model.train(
        data=args.data, imgsz=640, epochs=args.epochs, time=args.hours, batch=args.batch,
        workers=args.workers, amp=True, device=0, project=str(RUNS), name=args.name, exist_ok=False,
        save_period=1, fraction=args.fraction, lr0=args.lr0, freeze=args.freeze or None,
        seed=42, deterministic=False, plots=True, patience=100, cache=False,
    )
    print(json.dumps({"run": args.name, "dir": str(RUNS / args.name)}))


if __name__ == "__main__":
    main()
