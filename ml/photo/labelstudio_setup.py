"""Build the "kathmandu-review" project in a running local Label Studio, in one go.

    export LABEL_STUDIO_API_KEY=...        (read it with `read -s`; it is never printed or saved)
    python ml/photo/labelstudio_setup.py [--url http://localhost:8080]

What it does, in order:
  1. checks the files (tasks_claude.json, config.xml, the images folder) and that no project with this title exists
  2. creates the project with the two-label config (pothole, crack) and the labelling rules
  3. adds a Local files source storage for the images folder (it does NOT sync: the tasks already point at the files)
  4. imports tasks_claude.json (every task carries the old YOLO prediction; 443 also carry "claude-pass-1")
  5. sets the project's prediction model version to "claude-pass-1", so those boxes show up as pre-labels
  6. creates two saved tabs: validation photos, and training photos that have Claude labels
  7. prints the project URL and the counts it read BACK from Label Studio (not the ones it sent)
It never touches other projects, never deletes anything, and refuses to run if the project already exists.

Key types: a Personal Access Token (a long text starting "eyJ", exchanged for a short-lived access token)
or a legacy token (40 hex characters). Both work.
Only the standard library is used.
"""

import argparse
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from common import DATA

TITLE = "kathmandu-review"
MODEL_VERSION = "claude-pass-1"
FOLDER = DATA / "mapillary" / "labelstudio"
IMAGES = DATA / "mapillary" / "images"
INSTRUCTION = (
    "<b>pothole</b> = a hole in the road surface. <b>crack</b> = any crack (long, cross or alligator).<br>"
    "Do NOT label road markings, manholes, shadows, paving stones, shutters or brick walls.<br>"
    "Pre-labels (grey) are guesses: accept, move or delete them, add missed ones, then Submit. "
    "A photo with no damage must still be submitted (empty = no damage). "
    "If the photo is unusable (no road, blurred, sideways, magenta) press <b>Skip</b>.")


class ApiError(Exception):
    pass


def is_personal_access_token(key):
    """A PAT is a JWT: three dot-separated parts that start 'eyJ'. A legacy token is plain hex."""
    return key.startswith("eyJ") and key.count(".") == 2


class Api:
    """Tiny Label Studio client. The key is only ever placed in an Authorization header."""

    def __init__(self, base, key):
        self.base = base.rstrip("/")
        self._key = key
        self._access = None

    def _send(self, method, path, body=None, params=None, auth=True, retried=False):
        url = self.base + path + (("?" + urllib.parse.urlencode(params)) if params else "")
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if auth:
            if is_personal_access_token(self._key):
                if not self._access:
                    self._access = self._send("POST", "/api/token/refresh/", {"refresh": self._key}, auth=False)["access"]
                headers["Authorization"] = f"Bearer {self._access}"
            else:
                headers["Authorization"] = f"Token {self._key}"
        data = None if body is None else json.dumps(body).encode("utf-8")
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data, headers, method=method), timeout=300) as r:
                raw = r.read()
        except urllib.error.HTTPError as e:
            if e.code == 401 and auth and is_personal_access_token(self._key) and not retried:
                self._access = None  # the short-lived access token expired: refresh once and retry
                return self._send(method, path, body, params, auth, retried=True)
            detail = e.read().decode("utf-8", "replace")[:500]
            raise ApiError(f"{method} {path} -> HTTP {e.code}: {detail}") from None
        except urllib.error.URLError as e:
            raise ApiError(f"cannot reach {self.base} ({e.reason}). Is Label Studio running?") from None
        return json.loads(raw) if raw else None

    def get(self, path, **params):
        return self._send("GET", path, params=params or None)

    def post(self, path, body, **params):
        return self._send("POST", path, body, params or None)

    def patch(self, path, body):
        return self._send("PATCH", path, body)


# ---------------------------------------------------------------- checks and plans
def load_tasks(path):
    tasks = json.loads(Path(path).read_text(encoding="utf-8"))
    claude = sum(1 for t in tasks if any(p.get("model_version") == MODEL_VERSION for p in t.get("predictions", [])))
    return tasks, claude


def tab_plans(tasks):
    """The two saved tabs: (title, filter items, how many tasks the file says should match)."""
    def f(column, op, value):
        return {"filter": f"filter:tasks:data.{column}", "operator": op, "type": "String", "value": value}

    val = [f("split", "equal", "val")]
    train_labelled = [f("split", "equal", "train"), f("claude_status", "not_equal", "not_labelled")]
    n_val = sum(1 for t in tasks if t["data"].get("split") == "val")
    n_train = sum(1 for t in tasks if t["data"].get("split") == "train" and t["data"].get("claude_status") != "not_labelled")
    return [(f"1 - validation ({n_val})", val, n_val), (f"2 - train with Claude labels ({n_train})", train_labelled, n_train)]


def existing_projects(api):
    answer = api.get("/api/projects/", page_size=1000)
    return answer.get("results", []) if isinstance(answer, dict) else (answer or [])


def view_total(api, project_id, view_id):
    return api.get("/api/tasks/", view=view_id, project=project_id, page_size=1).get("total")


# ---------------------------------------------------------------- main
def run(api, base, tasks_path, config_path, images, say=print):
    config = Path(config_path).read_text(encoding="utf-8")
    tasks, claude_expected = load_tasks(tasks_path)
    if not Path(images).is_dir():
        raise SystemExit(f"Images folder not found: {images}")
    say(f"file check: {len(tasks)} tasks, {claude_expected} with {MODEL_VERSION} predictions")
    clash = [p for p in existing_projects(api) if p.get("title") == TITLE]
    if clash:
        raise SystemExit(f'A project named "{TITLE}" already exists (id {clash[0]["id"]}): {base}/projects/{clash[0]["id"]}/data\n'
                         "Not doing anything. Open that project, or delete it in Label Studio (Settings > Danger Zone) and run again.")

    project = api.post("/api/projects/", {
        "title": TITLE, "label_config": config, "sampling": "Sequential sampling", "show_skip_button": True,
        "show_instruction": True, "expert_instruction": INSTRUCTION,
        "description": "Review Claude's and YOLO's first-pass pothole/crack boxes on Mapillary photos"})
    pid = project["id"]
    say(f"created project {pid}")
    try:
        api.post("/api/storages/localfiles/", {"project": pid, "title": "mapillary images", "path": str(images),
                                               "use_blob_urls": True, "regex_filter": r".*\.jpg", "recursive_scan": False})
        say(f"added local files storage {images} (no sync)")
        sent = api.post(f"/api/projects/{pid}/import", tasks, commit_to_project="true")
        say(f"imported: {sent.get('task_count')} tasks, {sent.get('prediction_count')} predictions")
        # Only possible AFTER the import: Label Studio accepts a model version that already has predictions.
        api.patch(f"/api/projects/{pid}/", {"show_collab_predictions": True, "model_version": MODEL_VERSION})
        views = []
        for title, items, expected in tab_plans(tasks):
            view = api.post("/api/dm/views/", {"project": pid, "data": {
                "title": title, "ordering": ["tasks:id"], "filters": {"conjunction": "and", "items": items}}})
            views.append((view["id"], title, expected))
        say("created 2 saved tabs")
    except ApiError as e:
        raise SystemExit(f"Stopped halfway: {e}\nProject {pid} was created but is incomplete: {base}/projects/{pid}/data\n"
                         "Delete it in Label Studio (Settings > Danger Zone) and run again.") from None

    # Read everything back from Label Studio; never trust what we sent.
    state = api.get(f"/api/projects/{pid}/")
    totals = api.get("/api/tasks/", project=pid, page_size=1)
    per_version = api.get(f"/api/projects/{pid}/model-versions/")
    problems = []
    if totals.get("total") != len(tasks):
        problems.append(f"task count {totals.get('total')} != {len(tasks)} in the file")
    got_claude = per_version.get(MODEL_VERSION) if isinstance(per_version, dict) else None
    if got_claude != claude_expected:
        problems.append(f"{MODEL_VERSION} predictions {got_claude} != {claude_expected} expected")
    if state.get("model_version") != MODEL_VERSION or not state.get("show_collab_predictions"):
        problems.append(f"pre-label setting did not stick (model_version={state.get('model_version')!r})")
    say("")
    say(f"project:     {base}/projects/{pid}/data")
    say(f"tasks:       {totals.get('total')}")
    say(f"predictions: {totals.get('total_predictions')} in total; per version: {per_version}")
    say(f"pre-label model version: {state.get('model_version')!r}")
    for view_id, title, expected in views:
        n = view_total(api, pid, view_id)
        say(f'tab "{title}": {n} tasks  ({base}/projects/{pid}/data?tab={view_id})')
        if n != expected:
            problems.append(f'tab "{title}" shows {n}, expected {expected}')
    for p in problems:
        say(f"WARNING: {p}")
    say("all counts match" if not problems else "some counts do NOT match: see warnings above")
    return pid, problems


def main(argv=None, env=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default="http://localhost:8080")
    parser.add_argument("--tasks", default=str(FOLDER / "tasks_claude.json"))
    parser.add_argument("--config", default=str(FOLDER / "config.xml"))
    parser.add_argument("--images", default=str(IMAGES))
    args = parser.parse_args(argv)
    key = (os.environ if env is None else env).get("LABEL_STUDIO_API_KEY", "").strip()
    if not key:
        raise SystemExit("Set LABEL_STUDIO_API_KEY first (see the docstring). Nothing was done.")
    try:
        run(Api(args.url, key), args.url.rstrip("/"), args.tasks, args.config, args.images)
    except ApiError as e:
        raise SystemExit(f"Label Studio refused: {e}") from None


if __name__ == "__main__":
    main()
