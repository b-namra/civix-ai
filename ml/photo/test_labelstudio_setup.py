"""Tests for labelstudio_setup.py against a small fake Label Studio server (no real server, no real data).
Run: timeout 120 python -m unittest test_labelstudio_setup"""

import contextlib
import io
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import labelstudio_setup as ls

PAT = "eyJhbGciOi.SECRETPART.signature"   # looks like a Personal Access Token (a JWT)
LEGACY = "0123456789abcdef0123456789abcdef01234567"
ACCESS = "ACCESS-TOKEN-ABC"


def make_tasks():
    def pred(version, n):
        return {"model_version": version, "result": [{"x": 1}] * n}

    out = []
    for i in range(10):
        split = "val" if i < 4 else "train"
        status = "not_labelled" if (split == "train" and i >= 8) else "no_damage"
        preds = [pred("yolo-rdd-base-conf0.15", 0)] + ([pred(ls.MODEL_VERSION, 1)] if status != "not_labelled" else [])
        out.append({"data": {"image": f"/data/local-files/?d=images/{i}.jpg", "id": str(i), "split": split,
                             "claude_status": status}, "predictions": preds})
    return out  # 4 val, 6 train of which 4 labelled; 8 tasks carry claude-pass-1


class FakeLS:
    """Just enough of the Label Studio API, with the same rules the real one enforces."""

    def __init__(self, existing=()):
        self.projects = [{"id": 1, "title": t} for t in existing]
        self.tasks, self.views, self.storages, self.calls, self.refreshes = [], [], [], [], 0
        self.project = {}
        self.expire_once = False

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
                from urllib.parse import parse_qs, urlparse

                u = urlparse(self.path)
                q = {k: v[0] for k, v in parse_qs(u.query).items()}
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0)) or 0) or b"null")
                auth = self.headers.get("Authorization", "")
                fake.calls.append((self.command, u.path, auth.split(" ")[0]))
                if u.path == "/api/token/refresh/":
                    if body.get("refresh") != PAT:
                        return self.reply(401, {"detail": "bad token"})
                    fake.refreshes += 1
                    return self.reply(200, {"access": ACCESS})
                ok = auth in (f"Token {LEGACY}", f"Bearer {ACCESS}")
                if fake.expire_once and auth.startswith("Bearer"):
                    fake.expire_once, ok = False, False
                if not ok:
                    return self.reply(401, {"detail": "Authentication credentials were not provided."})
                return fake.route(self, self.command, u.path, q, body)

            do_GET = do_POST = do_PATCH = dispatch

        self.server = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{self.server.server_port}"

    def versions(self):
        counts = {}
        for t in self.tasks:
            for p in t.get("predictions", []):
                counts[p["model_version"]] = counts.get(p["model_version"], 0) + 1
        return counts

    def matches(self, task, items):
        for it in items:
            value = task["data"].get(it["filter"].split("data.")[1])
            equal = value == it["value"]
            if (it["operator"] == "equal") != equal:
                return False
        return True

    def route(self, h, method, path, q, body):
        if (method, path) == ("GET", "/api/projects/"):
            return h.reply(200, {"count": len(self.projects), "results": self.projects})
        if (method, path) == ("POST", "/api/projects/"):
            self.project = dict(body, id=7, model_version="", show_collab_predictions=True)
            self.projects.append(self.project)
            return h.reply(201, self.project)
        if (method, path) == ("POST", "/api/storages/localfiles/"):
            self.storages.append(body)
            return h.reply(201, dict(body, id=1))
        if (method, path) == ("POST", "/api/projects/7/import"):
            self.tasks = body
            return h.reply(201, {"task_count": len(body), "annotation_count": 0,
                                 "prediction_count": sum(len(t["predictions"]) for t in body)})
        if (method, path) == ("PATCH", "/api/projects/7/"):
            if body.get("model_version") and body["model_version"] not in self.versions():
                return h.reply(400, {"model_version": ["No such model version"]})  # the real rule
            self.project.update(body)
            return h.reply(200, self.project)
        if (method, path) == ("GET", "/api/projects/7/"):
            return h.reply(200, self.project)
        if (method, path) == ("GET", "/api/projects/7/model-versions/"):
            return h.reply(200, self.versions())
        if (method, path) == ("POST", "/api/dm/views/"):
            self.views.append(dict(body, id=len(self.views) + 1))
            return h.reply(201, {"id": len(self.views)})
        if (method, path) == ("GET", "/api/tasks/"):
            tasks = self.tasks
            if "view" in q:
                items = self.views[int(q["view"]) - 1]["data"]["filters"]["items"]
                tasks = [t for t in tasks if self.matches(t, items)]
            return h.reply(200, {"tasks": [], "total": len(tasks), "total_predictions": sum(len(t["predictions"]) for t in tasks)})
        return h.reply(404, {"detail": f"{method} {path}"})


class SetupTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        (self.tmp / "images").mkdir()
        (self.tmp / "tasks.json").write_text(json.dumps(make_tasks()))
        (self.tmp / "config.xml").write_text("<View><RectangleLabels name='label' toName='image'/></View>")

    def start(self, **kw):
        fake = FakeLS(**kw)
        url = fake.serve()
        self.addCleanup(fake.server.shutdown)
        return fake, url

    def run_main(self, url, key):
        out, err = io.StringIO(), io.StringIO()
        code = None
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                ls.main(["--url", url, "--tasks", str(self.tmp / "tasks.json"), "--config", str(self.tmp / "config.xml"),
                         "--images", str(self.tmp / "images")], env={"LABEL_STUDIO_API_KEY": key})
            except SystemExit as e:
                code = e.code
        return out.getvalue(), err.getvalue(), code

    def test_key_types_are_told_apart(self):
        self.assertTrue(ls.is_personal_access_token(PAT))
        self.assertFalse(ls.is_personal_access_token(LEGACY))

    def test_full_run_with_a_personal_access_token(self):
        fake, url = self.start()
        out, err, code = self.run_main(url, PAT)
        self.assertIsNone(code, err)
        self.assertEqual(fake.refreshes, 1)                                           # exchanged once for an access token
        self.assertTrue(all(c[2] == "Bearer" for c in fake.calls if c[1] != "/api/token/refresh/"))
        self.assertEqual(fake.project["model_version"], ls.MODEL_VERSION)             # pre-labels switched on, after the import
        self.assertEqual(fake.project["sampling"], "Sequential sampling")
        self.assertTrue(fake.project["show_skip_button"])
        self.assertEqual(fake.storages[0]["path"], str(self.tmp / "images"))
        self.assertFalse(any("sync" in c[1] for c in fake.calls))                     # no storage sync
        titles = [v["data"]["title"] for v in fake.views]
        self.assertEqual(titles, ["1 - validation (4)", "2 - train with Claude labels (4)"])
        self.assertIn("/projects/7/data", out)
        self.assertIn("tasks:       10", out)
        self.assertIn(f"'{ls.MODEL_VERSION}': 8", out)                                 # 8 tasks carry claude-pass-1
        self.assertIn('tab "1 - validation (4)": 4 tasks', out)
        self.assertIn('tab "2 - train with Claude labels (4)": 4 tasks', out)         # the filter really selects them
        self.assertIn("all counts match", out)

    def test_key_never_appears_in_output(self):
        for key in (PAT, LEGACY):
            fake, url = self.start()
            out, err, _ = self.run_main(url, key)
            for secret in (key, "SECRETPART", ACCESS):
                self.assertNotIn(secret, out + err)

    def test_legacy_token_is_sent_as_token_without_refresh(self):
        fake, url = self.start()
        _, err, code = self.run_main(url, LEGACY)
        self.assertIsNone(code, err)
        self.assertEqual(fake.refreshes, 0)
        self.assertTrue(all(c[2] == "Token" for c in fake.calls))

    def test_expired_access_token_is_refreshed_and_the_call_retried(self):
        fake, url = self.start()
        fake.expire_once = True
        _, err, code = self.run_main(url, PAT)
        self.assertIsNone(code, err)
        self.assertEqual(fake.refreshes, 2)

    def test_refuses_to_run_twice_and_touches_nothing(self):
        fake, url = self.start(existing=[ls.TITLE])
        out, err, code = self.run_main(url, LEGACY)
        self.assertIn("already exists", str(code))
        self.assertEqual([c for c in fake.calls if c[0] != "GET"], [])               # no write at all
        self.assertEqual(len(fake.projects), 1)

    def test_other_projects_are_left_alone(self):
        fake, url = self.start(existing=["some other project"])
        _, err, code = self.run_main(url, LEGACY)
        self.assertIsNone(code, err)
        self.assertEqual(fake.projects[0], {"id": 1, "title": "some other project"})
        self.assertEqual(len(fake.projects), 2)

    def test_bad_key_and_missing_key_stop_cleanly(self):
        fake, url = self.start()
        out, err, code = self.run_main(url, "wrong-key")
        self.assertIn("refused", str(code))
        self.assertNotIn("wrong-key", str(code) + out + err)
        out, err, code = self.run_main(url, "")
        self.assertIn("LABEL_STUDIO_API_KEY", str(code))

    def test_wrong_pre_label_count_is_reported_not_hidden(self):
        fake, url = self.start()
        real = fake.versions
        fake.versions = lambda: dict(real(), **{ls.MODEL_VERSION: real()[ls.MODEL_VERSION] - 1})
        out, _, _ = self.run_main(url, LEGACY)
        self.assertIn("WARNING", out)
        self.assertIn("do NOT match", out)

    def test_server_down_is_a_clear_message(self):
        out, err, code = self.run_main("http://127.0.0.1:9", LEGACY)
        self.assertIn("cannot reach", str(code))


if __name__ == "__main__":
    unittest.main()
