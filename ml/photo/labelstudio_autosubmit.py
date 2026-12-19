"""Turn Claude's first-pass labels into completed annotations in Label Studio, clearly marked AI-generated,
and build a 50-photo AUDIT tab so a person can check a sample.

    export LABEL_STUDIO_API_KEY=...            (read with `read -s`; never printed or saved)
    python ml/photo/labelstudio_autosubmit.py --dry        print what would happen, change nothing
    python ml/photo/labelstudio_autosubmit.py              do it

For each task that has a claude-pass-1 prediction (443):
  - Claude tagged it skip            -> a SKIPPED (cancelled) annotation, never "no damage"
  - otherwise                        -> a completed annotation copied unchanged from the prediction
        (an empty prediction becomes an empty annotation = "no damage")
Never touched: tasks that already have ANY annotation (yours are kept), and the tasks Claude did not label.

How an auto annotation is marked, so it can never be mistaken for a human label (five independent marks):
  1. annotation.parent_prediction = the claude-pass-1 prediction it was copied from
  2. every box carries origin="prediction" and meta {"ai_generated": true, "source": "claude-pass-1"}
  3. the task's meta gets {"ai_annotation": {...}}
  4. a CSV log (autosubmit_log.csv, column ai_generated) with one row per task
  5. a JSON log (autosubmit_log.json) with the ORIGINAL boxes, so a later edit by a person can be detected
After the first annotation is created it is read back and compared (canary); on any mismatch the script stops.

Audit: a seeded random sample (default 35 validation + 15 train; photos with boxes first) gets the task data field
audit_set="audit" and the saved tab "3 - AUDIT (50)". Open the tab, look at each photo, fix anything wrong, and press
UPDATE on every photo even when you agree (that is how "reviewed" is recorded). Then run:
    python ml/photo/finetune_kathmandu.py audit --export <your export.json>
"""

import argparse
import copy
import csv
import json
import os
import random
from datetime import datetime, timezone
from pathlib import Path

from labelstudio_setup import FOLDER, MODEL_VERSION, Api, ApiError

LOG_JSON, LOG_CSV = FOLDER / "autosubmit_log.json", FOLDER / "autosubmit_log.csv"
AUDIT_FIELD, AUDIT_VALUE = "audit_set", "audit"
CSV_COLUMNS = ["ai_generated", "task_id", "image_id", "split", "claude_status", "action", "annotation_id",
               "prediction_id", "n_boxes", "audit", "created_utc", "note"]
LABELLED = ("boxes", "no_damage", "skip")


# ---------------------------------------------------------------- pure helpers
def mark_ai(result):
    """Same boxes, plus the AI marks. Nothing about the boxes themselves changes."""
    out = copy.deepcopy(result)
    for item in out:
        item["origin"] = "prediction"
        item["meta"] = dict(item.get("meta") or {}, ai_generated=True, source=MODEL_VERSION)
    return out


def decide(task, prediction):
    """What to do with one task: ('create'|'cancel'|'keep_human'|'no_prediction', note)."""
    if task.get("total_annotations") or task.get("cancelled_annotations"):
        return "keep_human", "task already has an annotation: kept as is"
    if prediction is None:
        return "no_prediction", f"no {MODEL_VERSION} prediction found"
    return ("cancel", "Claude tagged it skip") if task["data"].get("claude_status") == "skip" else ("create", "")


def choose_audit(candidates, n_val=35, n_train=15, seed=11):
    """Seeded random sample. candidates: [{'task_id','split','has_boxes'}]. Within each split, photos with boxes
    come first; the rest fill the quota. Returns sorted task ids."""
    chosen = []
    for split, quota in (("val", n_val), ("train", n_train)):
        pool = sorted((c for c in candidates if c["split"] == split), key=lambda c: c["task_id"])
        rng = random.Random(f"{seed}:{split}")
        boxed = [c for c in pool if c["has_boxes"]]
        rest = [c for c in pool if not c["has_boxes"]]
        rng.shuffle(boxed)
        rng.shuffle(rest)
        chosen += [c["task_id"] for c in (boxed + rest)[:quota]]
    return sorted(chosen)


# ---------------------------------------------------------------- Label Studio reads
def fetch_tasks(api, project):
    tasks, page = [], 1
    while True:
        answer = api.get("/api/tasks/", project=project, page=page, page_size=500, fields="all")
        batch = answer["tasks"]
        tasks += batch
        if not batch or len(tasks) >= answer["total"]:
            return tasks
        page += 1


def fetch_prediction(api, task_id):
    answer = api.get("/api/predictions/", task=task_id)
    rows = answer.get("results", []) if isinstance(answer, dict) else (answer or [])
    mine = [p for p in rows if p.get("model_version") == MODEL_VERSION]
    return mine[-1] if mine else None


def load_log():
    if LOG_JSON.exists():
        return json.loads(LOG_JSON.read_text(encoding="utf-8"))
    return {"annotations": {}, "tasks": {}, "audit": []}


def save_log(log, rows):
    LOG_JSON.write_text(json.dumps(log, indent=1), encoding="utf-8")
    with LOG_CSV.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        w.writeheader()
        w.writerows(rows)


# ---------------------------------------------------------------- main
def run(api, base, project, dry, n_val, n_train, seed, say=print):
    info = api.get(f"/api/projects/{project}/")
    say(f'project {project}: "{info.get("title")}"')
    tasks = fetch_tasks(api, project)
    say(f"tasks in project: {len(tasks)}")
    candidates = [t for t in tasks if t["data"].get("claude_status") in LABELLED]
    untouched = [t for t in tasks if t["data"].get("claude_status") not in LABELLED]
    say(f"tasks Claude labelled: {len(candidates)}; tasks Claude did not label (never touched): {len(untouched)}")
    log = load_log()
    rows = {}
    if LOG_CSV.exists() and not dry:
        with LOG_CSV.open(encoding="utf-8", newline="") as f:
            rows = {int(r["task_id"]): r for r in csv.DictReader(f)}

    plan = []
    for t in candidates:
        already_ours = str(t["id"]) in log["tasks"]
        if already_ours:
            plan.append((t, "done_earlier", None, "created by an earlier run of this script"))
            continue
        pred = fetch_prediction(api, t["id"])
        action, note = decide(t, pred)
        plan.append((t, action, pred, note))
    counts = {a: sum(1 for p in plan if p[1] == a) for a in ("create", "cancel", "keep_human", "no_prediction", "done_earlier")}
    say(f"plan: create {counts['create']} completed annotations, {counts['cancel']} skipped (cancelled), "
        f"keep {counts['keep_human']} human-annotated tasks as they are, {counts['done_earlier']} already done earlier, "
        f"{counts['no_prediction']} with no prediction (not touched)")
    if counts["no_prediction"]:
        say("WARNING: some tasks are tagged but have no claude-pass-1 prediction on the server; they are left alone.")

    pool = [{"task_id": t["id"], "split": t["data"].get("split"),
             "has_boxes": t["data"].get("claude_status") == "boxes"}
            for t, a, _, _ in plan if a in ("create", "cancel", "done_earlier")]
    audit_ids = choose_audit(pool, n_val, n_train, seed)
    comp = {}
    for c in pool:
        if c["task_id"] in audit_ids:
            key = (c["split"], "boxes" if c["has_boxes"] else "no boxes")
            comp[key] = comp.get(key, 0) + 1
    say(f"audit set ({len(audit_ids)} tasks, seed {seed}): {dict(sorted(comp.items()))}")
    shortfall = sum(1 for c in pool if c["split"] == "train" and c["has_boxes"]) - sum(v for (s, b), v in comp.items() if s == "train" and b == "boxes")
    if shortfall > 0:
        say(f"note: {shortfall} train photos with boxes are NOT in the audit (train quota is {n_train}); raise --audit-train to include them")
    if dry:
        first = next((p for p in plan if p[1] in ("create", "cancel")), None)
        if first:
            t, action, pred, _ = first
            say(f"example (task {t['id']}, image {t['data'].get('id')}): {action}, parent_prediction={pred['id']}, "
                f"{len(pred['result'])} boxes, marks: origin=prediction + meta.ai_generated")
        say("DRY RUN: nothing was changed.")
        return

    created_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    first_done = bool(log["annotations"])
    for t, action, pred, note in plan:
        if action not in ("create", "cancel"):
            if str(t["id"]) not in log["tasks"]:
                rows[t["id"]] = _row(t, action, "", pred, 0, False, created_utc, note)
            continue
        cancelled = action == "cancel"
        result = [] if cancelled else mark_ai(pred["result"])
        body = {"result": result, "was_cancelled": cancelled, "parent_prediction": pred["id"], "lead_time": 0, "ground_truth": False}
        ann = api.post(f"/api/tasks/{t['id']}/annotations/", body)
        if not first_done:  # canary: read the first one back before creating 442 more
            back = api.get(f"/api/annotations/{ann['id']}/")
            if (back.get("was_cancelled") != cancelled or back.get("parent_prediction") != pred["id"]
                    or _boxes(back.get("result")) != _boxes(pred["result"] if not cancelled else [])):
                raise SystemExit(f"Canary failed: annotation {ann['id']} does not read back as sent. Stopped after 1 annotation. "
                                 "Delete it in Label Studio (the project is otherwise untouched) and tell Claude.")
            say(f"canary ok: annotation {ann['id']} read back identical")
            first_done = True
        log["annotations"][str(ann["id"])] = {"task_id": t["id"], "image_id": t["data"].get("id"), "prediction_id": pred["id"],
                                              "cancelled": cancelled, "original_boxes": _boxes(pred["result"] if not cancelled else []),
                                              "created_utc": created_utc}
        log["tasks"][str(t["id"])] = ann["id"]
        api.patch(f"/api/tasks/{t['id']}/", {"meta": dict(t.get("meta") or {}, ai_annotation={
            "annotation_id": ann["id"], "source": MODEL_VERSION, "ai_generated": True,
            "status": "skipped" if cancelled else "completed", "created_utc": created_utc})})
        rows[t["id"]] = _row(t, "cancelled" if cancelled else "created", ann["id"], pred, len(pred["result"]) if not cancelled else 0,
                             t["id"] in audit_ids, created_utc, note)
        save_log(log, list(rows.values()))

    # Audit tag + tab (tab filters cannot list task ids, so the tasks carry a data field)
    by_id = {t["id"]: t for t in tasks}
    for tid in audit_ids:
        data = by_id[tid]["data"]
        if data.get(AUDIT_FIELD) != AUDIT_VALUE:
            api.patch(f"/api/tasks/{tid}/", {"data": dict(data, **{AUDIT_FIELD: AUDIT_VALUE})})
        if tid in rows:
            rows[tid]["audit"] = "yes"
    log["audit"] = audit_ids
    save_log(log, list(rows.values()))
    title = f"3 - AUDIT ({len(audit_ids)})"
    views = api.get("/api/dm/views/", project=project)
    views = views.get("results", []) if isinstance(views, dict) else (views or [])
    if any(v.get("data", {}).get("title", v.get("title")) == title for v in views):
        say(f'tab "{title}" already exists: left as is')
        view_id = next(v["id"] for v in views if v.get("data", {}).get("title", v.get("title")) == title)
    else:
        view_id = api.post("/api/dm/views/", {"project": project, "data": {
            "title": title, "ordering": ["tasks:id"],
            "filters": {"conjunction": "and", "items": [{"filter": f"filter:tasks:data.{AUDIT_FIELD}", "operator": "equal",
                                                          "type": "String", "value": AUDIT_VALUE}]}}})["id"]

    # Read back from Label Studio
    after = fetch_tasks(api, project)
    ours = [t for t in after if str(t["id"]) in log["tasks"]]
    made = sum(1 for t in ours if t.get("total_annotations"))
    skipped = sum(1 for t in ours if t.get("cancelled_annotations"))
    leftover = [t for t in after if t["data"].get("claude_status") not in LABELLED and (t.get("total_annotations") or t.get("cancelled_annotations"))]
    tab_total = api.get("/api/tasks/", view=view_id, project=project, page_size=1)["total"]
    say("")
    say(f"AI-generated annotations on the server: {made} completed, {skipped} skipped (log: {LOG_CSV})")
    say(f"unlabelled tasks with an annotation (must be 0): {len(leftover)}")
    say(f'tab "{title}": {tab_total} tasks  {base}/projects/{project}/data?tab={view_id}')
    if tab_total != len(audit_ids) or leftover:
        say("WARNING: counts do not match what was planned. Check above before using the labels.")


def _boxes(result):
    """Class and corners in percent, rounded: what 'the same box' means."""
    return sorted((r["value"]["rectanglelabels"][0], round(r["value"]["x"], 2), round(r["value"]["y"], 2),
                   round(r["value"]["width"], 2), round(r["value"]["height"], 2))
                  for r in (result or []) if r.get("type") == "rectanglelabels")


def _row(t, action, annotation_id, pred, n_boxes, audit, created_utc, note):
    return {"ai_generated": f"AI-GENERATED ({MODEL_VERSION})" if action in ("created", "cancelled") else "no",
            "task_id": t["id"], "image_id": t["data"].get("id"), "split": t["data"].get("split"),
            "claude_status": t["data"].get("claude_status"), "action": action, "annotation_id": annotation_id,
            "prediction_id": pred["id"] if pred else "", "n_boxes": n_boxes, "audit": "yes" if audit else "",
            "created_utc": created_utc if action in ("created", "cancelled") else "", "note": note}


def main(argv=None, env=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default="http://localhost:8080")
    parser.add_argument("--project", type=int, default=3)
    parser.add_argument("--dry", action="store_true", help="print the plan and the audit set; change nothing")
    parser.add_argument("--audit-val", type=int, default=35)
    parser.add_argument("--audit-train", type=int, default=15)
    parser.add_argument("--seed", type=int, default=11)
    args = parser.parse_args(argv)
    key = (os.environ if env is None else env).get("LABEL_STUDIO_API_KEY", "").strip()
    if not key:
        raise SystemExit("Set LABEL_STUDIO_API_KEY first (see the docstring). Nothing was done.")
    try:
        run(Api(args.url, key), args.url.rstrip("/"), args.project, args.dry, args.audit_val, args.audit_train, args.seed)
    except ApiError as e:
        raise SystemExit(f"Label Studio refused: {e}") from None


if __name__ == "__main__":
    main()
