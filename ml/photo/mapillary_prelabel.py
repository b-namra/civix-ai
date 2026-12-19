"""Pre-label the sampled photos with the RDD model and export for Label Studio.

    python ml/photo/mapillary_prelabel.py [--run rdd_base] [--conf 0.15]

Reads <data>/mapillary/images + sample.csv, writes to <data>/mapillary/labelstudio/:
  tasks.json     one task per photo, with the model's boxes as editable pre-annotations
  config.xml     the labelling screen: exactly two labels, pothole and crack
  summary.json   counts (boxes per label, photos with no box)
Label mapping: pothole -> pothole; longitudinal, transverse and alligator crack -> crack.
conf 0.15 is the cut-off that gave the best F1 on India validation: low on purpose, so the
person correcting deletes wrong boxes and adds missed ones instead of starting empty.
These are model guesses, not labels. Nothing here is ground truth until a person corrects it.
"""

import argparse
import csv
import json
from collections import Counter
from urllib.parse import quote

from common import DATA

OUT = DATA / "mapillary"
MAP = {0: "crack", 1: "crack", 2: "crack", 3: "pothole"}  # D00, D10, D20, D40
CONFIG = """<View>
  <Image name="image" value="$image" zoom="true" zoomControl="true"/>
  <RectangleLabels name="label" toName="image">
    <Label value="pothole" background="#e53935"/>
    <Label value="crack" background="#fb8c00"/>
  </RectangleLabels>
</View>
"""


def to_result(box_xyxy, width, height, cls, conf):
    """Label Studio wants percent of the image, top-left corner plus width and height."""
    x1, y1, x2, y2 = (float(v) for v in box_xyxy)
    return {"from_name": "label", "to_name": "image", "type": "rectanglelabels",
            "original_width": width, "original_height": height, "image_rotation": 0, "score": round(float(conf), 4),
            "value": {"x": 100 * x1 / width, "y": 100 * y1 / height, "width": 100 * (x2 - x1) / width,
                      "height": 100 * (y2 - y1) / height, "rotation": 0, "rectanglelabels": [MAP[int(cls)]]}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", default="rdd_base")
    parser.add_argument("--conf", type=float, default=0.15)
    args = parser.parse_args()
    from train_rdd import RUNS, configure

    configure()
    from PIL import Image
    from ultralytics import YOLO

    model = YOLO(str(RUNS / args.run / "weights" / "best.pt"))
    with (OUT / "sample.csv").open(newline="", encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if (OUT / "images" / f"{r['id']}.jpg").exists()]
    tasks, boxes, empty = [], Counter(), 0
    for start in range(0, len(rows), 16):
        batch = rows[start:start + 16]
        results = model.predict([str(OUT / "images" / f"{r['id']}.jpg") for r in batch], imgsz=640,
                                conf=args.conf, agnostic_nms=True, device=0, verbose=False)
        for row, res in zip(batch, results):
            height, width = res.orig_shape
            found = [to_result(b, width, height, c, s) for b, c, s in
                     zip(res.boxes.xyxy.tolist(), res.boxes.cls.tolist(), res.boxes.conf.tolist())]
            boxes.update(r["value"]["rectanglelabels"][0] for r in found)
            empty += not found
            task = {"data": {"image": f"/data/local-files/?d={quote('images/' + row['id'] + '.jpg')}", "id": row["id"],
                             "split": row["split"], "cell": row["cell"], "captured_at": row["captured_at"],
                             "creator": row["creator"]}}
            if found:
                task["predictions"] = [{"model_version": f"{args.run}-best-conf{args.conf}",
                                        "score": sum(r["score"] for r in found) / len(found), "result": found}]
            tasks.append(task)
    folder = OUT / "labelstudio"
    folder.mkdir(exist_ok=True)
    (folder / "tasks.json").write_text(json.dumps(tasks), encoding="utf-8")
    (folder / "config.xml").write_text(CONFIG, encoding="utf-8")
    summary = {"photos": len(tasks), "photos_with_no_box": empty, "boxes": dict(boxes), "conf": args.conf,
               "per_split": dict(Counter(t["data"]["split"] for t in tasks))}
    (folder / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
