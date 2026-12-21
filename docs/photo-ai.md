# Photo AI (road-damage detector)

The app has a detector **interface**, not a model. No weights, images or datasets
are in this repository (`.gitignore` refuses `models/`, `*.onnx` and `*.pt`).

## How it works

* `CIVIX_DAMAGE_MODEL` is the path to an ONNX file. When it is unset, missing or
  can't be loaded, photo AI is off: reports with photos say
  `"photo_ai": {"status": "not_assessed", "reason": "..."}`.
* The Celery worker runs `civix.assess_photos` every 30 s
  (`PHOTO_AI_POLL_SECONDS`). It looks at photos of citizen reports from the last
  2 days that have no assessment yet, fetches each from object storage, runs the
  detector and stores the class, box, confidence and model version in
  `photo_assessments`. A photo still not uploaded an hour after its report is
  recorded as `FAILED`.
* If the report is linked to a road and the strongest detection means something
  for getting through (`CLASS_CONDITION` in `app/photoai/jobs.py`: pothole and
  alligator crack are "difficult", a fallen tree "impassable"; cracks say
  nothing), it goes to road evidence as a photo-model result. The usual rules
  apply: photo weight is capped, and photos alone never make a road
  `LIKELY_BLOCKED`, so one photo can never close a road. Only an official closure
  removes a road from routing.
* Detections weaker than `PHOTO_AI_MIN_CONFIDENCE` (0.25) are dropped.

## Export note for Terminal 1 (YOLO `.pt` to ONNX)

Run this where the trained weights are (Ultralytics installed), with your own
path to `best.pt`:

```
yolo export model=<path to best.pt> format=onnx imgsz=640 opset=17 simplify=True
```

or from Python:

```
python -c "from ultralytics import YOLO; YOLO(r'<path to best.pt>').export(format='onnx', imgsz=640, opset=17, simplify=True)"
```

This writes `best.onnx` next to `best.pt`. Keep the default `nms=False`: the
app does its own non-maximum suppression and expects the raw output
`1 x (4 + classes) x N`. Ultralytics puts the class names in the file's metadata,
which the app reads. To give the model a readable version, put a `best.json`
beside it: `{"model_version": "rdd2022-yolo11n-19ep"}` (a short hash of the file
is always added).

Then point the worker at it:

* local run: `CIVIX_DAMAGE_MODEL=D:\path\to\best.onnx`
* docker compose: put the file in a folder, set `CIVIX_MODEL_DIR` to that folder
  and `CIVIX_DAMAGE_MODEL=/models/best.onnx`. The folder is mounted read-only.

The worker image installs `onnxruntime`, `numpy` and `pillow` (`pip install
".[photo-ai]"`).
