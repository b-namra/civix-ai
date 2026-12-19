"""Tests for labelstudio_autosubmit.py against a fake Label Studio (no real server, no real data).
Run: timeout 120 python -m unittest test_labelstudio_autosubmit"""

import contextlib
import csv
import io
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse

import labelstudio_autosubmit as au

KEY = "0123456789abcdef0123456789abcdef01234567"


def box(label, x, y, w, h):
    return {"id": f"r{x}", "from_name": "label", "to_name": "image", "type": "rectanglelabels",
            "value": {"x": x, "y": y, "width": w, "height": h, "rotation": 0, "rectanglelabels": [label]}, "score": 0.6}


def make_world():
    """task id -> dict. 8 val (2 boxes, 4 no damage, 2 skip); 12 train (4 boxes, 2 no damage, 1 skip, 5 not labelled);
    train task 9 (boxes) already has a HUMAN annotation."""
    tasks, preds = {}, {}
    plan = [("val", "boxes")] * 2 + [("val", "no_damage")] * 4 + [("val", "skip")] * 2 + \
           [("train", "boxes")] * 4 + [("train", "no_damage")] * 2 + [("train", "skip")] + [("train", "not_labelled")] * 5
    for i, (split, status) in enumerate(plan, start=1):
        tasks[i] = {"id": i, "data": {"image": f"/data/local-files/?d=images/{i}.jpg", "id": f"img{i}", "split": split,
                                      "claude_status": status}, "meta": {}, "annotations": []}
        if status != "not_labelled":
            result = [box("pothole", 10 + i, 20, 10, 10)] if status == "boxes" else []
            preds[i] = [{"id": 1000 + i, "model_version": "yolo-rdd-base-conf0.15", "result": []},
                        {"id": 2000 + i, "model_version": au.MODEL_VERSION, "result": result}]
    tasks[9]["annotations"].append({"id": 5000, "result": [], "was_cancelled": False, "parent_prediction": None})
    return tasks, preds


class FakeLS:
    def __init__(self):
        self.tasks, self.preds = make_world()
        self.views, self.writes, self.next_ann, self.corrupt = [], [], 1, False
        self.anns = {}

    def serve(self):
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def reply(self, code, data):
                raw = json.dumps(data).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def dispatch(self):
                u = urlparse(self.path)
                q = {k: v[0] for k, v in parse_qs(u.query).items()}
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0)) or 0) or b"null")
                if self.headers.get("Authorization") != f"Token {KEY}":
                    return self.reply(401, {"detail": "no"})
                if self.command != "GET":
                    fake.writes.append((self.command, u.path))
                return fake.route(self, self.command, u.path, q, body)

            do_GET = do_POST = do_PATCH = dispatch

        self.server = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{self.server.server_port}"

    def view_task(self, t):
        done = [a for a in t["annotations"] if not a["was_cancelled"]]
        return {"id": t["id"], "data": t["data"], "meta": t["meta"], "total_annotations": len(done),
                "cancelled_annotations": len(t["annotations"]) - len(done)}

    def route(self, h, method, path, q, body):
        parts = path.strip("/").split("/")
        if (method, path) == ("GET", "/api/projects/3/"):
            return h.reply(200, {"id": 3, "title": "kathmandu-review"})
        if (method, path) == ("GET", "/api/tasks/"):
            rows = [self.view_task(t) for t in self.tasks.values()]
            if "view" in q:
                rows = [r for r in rows if r["data"].get(au.AUDIT_FIELD) == au.AUDIT_VALUE]
            page, size = int(q.get("page", 1)), int(q.get("page_size", 100))
            return h.reply(200, {"tasks": rows[(page - 1) * size: page * size], "total": len(rows)})
        if (method, path) == ("GET", "/api/predictions/"):
            return h.reply(200, self.preds.get(int(q["task"]), []))
        if method == "POST" and parts[:2] == ["api", "tasks"] and parts[-1] == "annotations":
            task = self.tasks[int(parts[2])]
            if not isinstance(body.get("result"), list):
                return h.reply(400, {"detail": "result must be list"})
            ann = {"id": self.next_ann, "task": task["id"], **body}
            self.next_ann += 1
            task["annotations"].append(ann)
            self.anns[ann["id"]] = dict(ann, result=[] if self.corrupt else ann["result"])
            return h.reply(201, ann)
        if method == "GET" and parts[:2] == ["api", "annotations"]:
            return h.reply(200, self.anns[int(parts[2])])
        if method == "PATCH" and parts[:2] == ["api", "tasks"]:
            t = self.tasks[int(parts[2])]
            for k in ("meta", "data"):
                if k in body:
                    t[k] = body[k]
            return h.reply(200, self.view_task(t))
        if (method, path) == ("GET", "/api/dm/views/"):
            return h.reply(200, self.views)
        if (method, path) == ("POST", "/api/dm/views/"):
            self.views.append(dict(body, id=len(self.views) + 1))
            return h.reply(201, {"id": len(self.views)})
        return h.reply(404, {"detail": f"{method} {path}"})


class AutosubmitTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        tmp = Path(self._tmp.name)
        for p in (mock.patch.object(au, "LOG_JSON", tmp / "log.json"), mock.patch.object(au, "LOG_CSV", tmp / "log.csv")):
            p.start()
            self.addCleanup(p.stop)
        self.fake = FakeLS()
        self.url = self.fake.serve()
        self.addCleanup(self.fake.server.shutdown)

    def run_main(self, *extra, key=KEY):
        out, err, code = io.StringIO(), io.StringIO(), None
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                au.main(["--url", self.url, "--audit-val", "4", "--audit-train", "2", *extra], env={"LABEL_STUDIO_API_KEY": key})
            except SystemExit as e:
                code = e.code
        return out.getvalue(), err.getvalue(), code

    def test_dry_run_prints_the_plan_and_changes_nothing(self):
        out, err, code = self.run_main("--dry")
        self.assertIsNone(code, err)
        self.assertEqual(self.fake.writes, [])                                  # not a single write request
        self.assertFalse(au.LOG_JSON.exists() or au.LOG_CSV.exists())
        self.assertIn("create 11 completed annotations, 3 skipped (cancelled), keep 1 human-annotated", out)
        self.assertIn("never touched): 5", out)
        self.assertIn("DRY RUN", out)

    def test_real_run_creates_marked_annotations_and_leaves_the_rest_alone(self):
        out, err, code = self.run_main()
        self.assertIsNone(code, err)
        t = self.fake.tasks
        # the human's annotation is untouched
        self.assertEqual([a["id"] for a in t[9]["annotations"]], [5000])
        # unlabelled tasks have nothing
        self.assertTrue(all(t[i]["annotations"] == [] and t[i]["meta"] == {} for i in range(16, 21)))
        # a boxes task: completed, copied unchanged, linked to the prediction, marked AI
        a = t[1]["annotations"][0]
        self.assertFalse(a["was_cancelled"])
        self.assertEqual(a["parent_prediction"], 2001)
        self.assertEqual(a["result"][0]["value"], self.fake.preds[1][1]["result"][0]["value"])
        self.assertEqual((a["result"][0]["origin"], a["result"][0]["meta"]["ai_generated"]), ("prediction", True))
        self.assertEqual(a["lead_time"], 0)
        self.assertTrue(t[1]["meta"]["ai_annotation"]["ai_generated"])
        # a no-damage task: completed and EMPTY
        a = t[3]["annotations"][0]
        self.assertEqual((a["was_cancelled"], a["result"]), (False, []))
        # a skip task: cancelled, not "no damage"
        skip = next(i for i in t if t[i]["data"]["claude_status"] == "skip")
        a = t[skip]["annotations"][0]
        self.assertEqual((a["was_cancelled"], a["result"]), (True, []))
        self.assertEqual(sum(len(x["annotations"]) for x in t.values()), 1 + 11 + 3)

    def test_logs_mark_every_row_ai_and_keep_the_original_boxes(self):
        self.run_main()
        with au.LOG_CSV.open(encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        created = [r for r in rows if r["action"] in ("created", "cancelled")]
        self.assertEqual(len(created), 14)
        self.assertTrue(all(r["ai_generated"].startswith("AI-GENERATED") for r in created))
        human = next(r for r in rows if r["task_id"] == "9")
        self.assertEqual((human["action"], human["ai_generated"]), ("keep_human", "no"))
        log = json.loads(au.LOG_JSON.read_text(encoding="utf-8"))
        ann_id = str(log["tasks"]["1"])
        self.assertEqual(log["annotations"][ann_id]["original_boxes"], [["pothole", 11.0, 20.0, 10.0, 10.0]])
        self.assertNotIn("9", log["tasks"])                                       # the human's task is not an AI task

    def test_audit_set_tab_and_rerun_is_harmless(self):
        out, _, _ = self.run_main()
        tagged = [i for i, t in self.fake.tasks.items() if t["data"].get(au.AUDIT_FIELD) == au.AUDIT_VALUE]
        self.assertEqual(len(tagged), 6)
        splits = [self.fake.tasks[i]["data"]["split"] for i in tagged]
        self.assertEqual((splits.count("val"), splits.count("train")), (4, 2))
        self.assertNotIn(9, tagged)                                                # never audit a human's own task
        self.assertTrue(all(i <= 15 for i in tagged))                              # never an unlabelled task
        self.assertEqual([v["data"]["title"] for v in self.fake.views], ["3 - AUDIT (6)"])
        self.assertIn("3 - AUDIT (6)\": 6 tasks", out)
        before = sum(len(t["annotations"]) for t in self.fake.tasks.values())
        out2, _, code = self.run_main()
        self.assertIsNone(code)
        self.assertEqual(sum(len(t["annotations"]) for t in self.fake.tasks.values()), before)   # nothing duplicated
        self.assertEqual(len(self.fake.views), 1)                                  # no second tab
        self.assertEqual([i for i, t in self.fake.tasks.items() if t["data"].get(au.AUDIT_FIELD)], tagged)  # same set

    def test_canary_stops_after_one_annotation_if_read_back_differs(self):
        self.fake.corrupt = True
        out, err, code = self.run_main()
        self.assertIn("Canary failed", str(code))
        self.assertEqual(sum(len(t["annotations"]) for t in self.fake.tasks.values()), 2)   # human's + exactly 1

    def test_key_is_never_printed_and_missing_key_stops(self):
        out, err, _ = self.run_main()
        self.assertNotIn(KEY, out + err)
        _, _, code = self.run_main(key="")
        self.assertIn("LABEL_STUDIO_API_KEY", str(code))


class AuditChoiceTests(unittest.TestCase):
    def cands(self):
        return ([{"task_id": i, "split": "val", "has_boxes": i <= 3} for i in range(1, 41)] +
                [{"task_id": i, "split": "train", "has_boxes": i <= 130} for i in range(100, 140)])

    def test_quota_boxes_first_and_seeded(self):
        a = au.choose_audit(self.cands(), 10, 5, seed=1)
        self.assertEqual(sum(1 for i in a if i < 100), 10)
        self.assertEqual(sum(1 for i in a if i >= 100), 5)
        self.assertTrue({1, 2, 3} <= set(a))                                     # every val photo with boxes is in
        self.assertTrue(all(i <= 130 for i in a if i >= 100))                    # train quota filled with box photos first
        self.assertEqual(a, au.choose_audit(self.cands(), 10, 5, seed=1))
        self.assertNotEqual(a, au.choose_audit(self.cands(), 10, 5, seed=2))

    def test_small_pools_and_marks(self):
        self.assertEqual(len(au.choose_audit(self.cands()[:5], 10, 5)), 5)
        result = [box("crack", 1, 2, 3, 4)]
        marked = au.mark_ai(result)
        self.assertEqual(marked[0]["value"], result[0]["value"])
        self.assertNotIn("origin", result[0])                                    # the input is not modified


if __name__ == "__main__":
    unittest.main()
