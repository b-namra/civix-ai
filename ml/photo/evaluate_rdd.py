"""Per-class and overall precision / recall / F1 of a YOLO run on the RDD India validation split.

    python ml/photo/evaluate_rdd.py --run rdd_base [--data rdd_india_val.yaml] [--weights best.pt]

F1 comes from Ultralytics' own curves: a box counts as right when it overlaps a
true box by IoU >= 0.5 and has the right class. Reported at two confidence cut-offs:
  fixed 0.25        a sensible default, not tuned on the data
  best              the cut-off that maximises the average F1 on this same split
                    (optimistic: it was picked by looking at these photos)
"overall" is the plain average of the four class F1 values (macro).
"""

import argparse
import json

import numpy as np
from common import DATA, HERE
from train_rdd import RUNS, configure

NAMES = ["longitudinal_crack", "transverse_crack", "alligator_crack", "pothole"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    parser.add_argument("--data", default=str(DATA / "rdd_yolo" / "rdd_india_val.yaml"))
    parser.add_argument("--weights", default="best.pt")
    parser.add_argument("--out", default=None)
    args = parser.parse_args()
    configure()
    from ultralytics import YOLO

    model = YOLO(str(RUNS / args.run / "weights" / args.weights))
    res = model.val(data=args.data, imgsz=640, batch=16, workers=2, device=0, plots=False,
                    project=str(RUNS / args.run), name="val_report", exist_ok=True, verbose=False)
    box = res.box
    px = np.linspace(0, 1, 1000)
    f1_curve, p_curve, r_curve = box.f1_curve, box.p_curve, box.r_curve  # (classes, 1000)
    best_i = int(np.argmax(f1_curve.mean(0)))
    report = {"run": args.run, "weights": args.weights, "map50": float(box.map50), "map50_95": float(box.map), "classes": {}}
    for label, i in (("conf_0.25", 250), ("best_conf", best_i)):
        entry = {"confidence": float(px[i]), "per_class": {}}
        for c, name in enumerate(NAMES):
            entry["per_class"][name] = {"precision": float(p_curve[c, i]), "recall": float(r_curve[c, i]),
                                        "f1": float(f1_curve[c, i])}
        entry["overall_macro_f1"] = float(f1_curve[:, i].mean())
        entry["overall_macro_precision"] = float(p_curve[:, i].mean())
        entry["overall_macro_recall"] = float(r_curve[:, i].mean())
        report["classes"][label] = entry
    report["per_class_map50"] = {n: float(box.ap50[k]) for k, n in enumerate(NAMES)}
    report["per_class_map50_95"] = {n: float(box.all_ap[k].mean()) for k, n in enumerate(NAMES)}
    report["val_instances_per_class"] = {n: int(res.nt_per_class[k]) for k, n in enumerate(NAMES)}
    out = args.out or str(HERE / "results" / f"{args.run}_metrics.json")
    (HERE / "results").mkdir(exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
