# Merge plan: PRs #6–#15 into `integration/trust-stack`

Nothing here has been merged. This is the order to merge in, the conflicts to expect,
and the focused tests to run after each step. `main` is not touched; `data/osm-map` is
never merged.

## How this was checked

On 21 December 2026 every PR was trial-merged, in the order below, into a throwaway
detached copy of `integration/trust-stack` on the build machine (no branch was changed
and nothing was pushed). The conflicts listed are the ones that trial hit. After
resolving them as described, the tests named under each step all passed together
(117 tests), and so did the whole unit suite plus the duplicate-review and
report-pipeline integration tests (304 tests). Migrations ran cleanly to `0012_alerts`
on an empty database. `mypy app` reported 32 errors against 30 on `integration` today:
1 new in `app/api/routes/duplicates.py` (an untyped return, PR #13), 1 missing type
stub in `app/photoai/detector.py` (PR #8), and 1 fewer in `operations.py`; the rest
were already there.

PR heads used: #6 `e8b9c2a`, #7 `344290d`, #8 `2ff1e33`, #9 `9a5dd0b`, #10 `2806d47`,
#11 `c6adf1a`, #12 `51b198d`, #13 `e179f4b`, #14 `2d6cbaa`, #15 `5cad815`. If a PR has
new commits by the time you merge, run its step's tests again.

## Before you start

* Use **Create a merge commit** for #7, #8, #9 and #12, not squash. They are stacked
  (#8 contains #7, #9 contains #8, #12 contains #9). Squashing #7 first leaves #8
  carrying the same changes as different commits, which can then conflict.
* The other PRs (#10, #11, #13, #14, #15) are each based on `integration/trust-stack`
  and can be squashed or merged.
* `docs/openapi.json` merged cleanly in the trial and matched a fresh export at the
  end. Still re-export after the last step: `python scripts/export_openapi.py`.

Test environment for every step (adjust the database URL):

```
export PYTHONPATH=. TRIP_STORE=memory RATE_LIMIT_STORE=memory \
  DATABASE_URL=postgresql+asyncpg://civix:civix@localhost:5432/civix_test \
  REDIS_TEST_URL=redis://localhost:6379/5
alembic upgrade head
```

Every command below has a time limit; none runs the full suite.

## Order

### 1. #7 `feat/leftovers` (no conflicts)

Contains the backend commit of #6 (the citizen's own reports list), the risk-table
fixes and the phase D gate.

```
timeout 300 python -m pytest -q tests/integration/test_my_reports.py \
  tests/integration/test_phase_d_gate.py tests/unit/test_risk_table.py
```

### 2. #8 `feat/photo-ai` (no conflicts; adds migration 0011)

```
alembic upgrade head
timeout 300 python -m pytest -q tests/integration/test_migrations.py \
  tests/integration/test_photo_ai_job.py tests/unit/test_photo_ai.py tests/unit/test_compose.py
```

### 3. #9 `feat/alerts` (no conflicts; adds migration 0012)

```
alembic upgrade head
timeout 300 python -m pytest -q tests/integration/test_migrations.py \
  tests/integration/test_alerts.py tests/unit/test_alert_parts.py
```

### 4. #12 `feat/deploy` (no conflicts)

```
timeout 300 python -m pytest -q tests/integration/test_upload_limits.py tests/unit/test_production.py
```

### 5. #10 `feat/open311` (no conflicts)

```
timeout 300 python -m pytest -q tests/integration/test_open311.py
```

### 6. #11 `feat/flood-replay` (no conflicts)

```
timeout 300 python -m pytest -q tests/unit/test_replay_scenarios.py tests/unit/test_replay.py \
  tests/unit/test_routing_api.py
```

### 7. #13 `feat/duplicates-offices` (3 conflicting files; keep both sides in each)

* `app/roadevidence/rules.py`: two new blocks in `Params` at the same place. Keep the
  `merge_*` settings (from #13) **and** the `alert_*` settings (from #9).
* `app/infrastructure/config.py`: two new settings at the same place. Keep
  `duplicate_matcher` (from #13) **and** `replay_rain_dir` (from #11).
* `docs/api-changes.md`: keep both new sections; in the list of environment
  variables near the end, make one line that names both `DUPLICATE_MATCHER` and
  `REPLAY_RAIN_DIR` (keeping both lines would repeat the other names).

```
timeout 300 python -m pytest -q tests/integration/test_merge_split_and_offices.py \
  tests/unit/test_merge_params_and_offices.py tests/integration/test_duplicate_review.py \
  tests/integration/test_report_pipeline.py tests/unit/test_alert_parts.py
```

### 8. #14 `feat/upload-limits` (1 conflicting file)

* `docs/api-changes.md`: the Photo uploads section (#14) and the Open311 section (#10)
  were added at the same place. Keep both.

```
timeout 300 python -m pytest -q tests/integration/test_upload_complete.py \
  tests/unit/test_upload_checks.py tests/integration/test_upload_limits.py
```

### 9. #15 `feat/signin-limit` (no conflicts)

It changes the shared `World` fixture in `tests/integration/test_road_updates_api.py`
(a fresh sign-in limiter per test), so run the tests that use it too.

```
timeout 300 python -m pytest -q tests/integration/test_signin_limit.py \
  tests/integration/test_road_updates_api.py tests/integration/test_alerts.py
```

### 10. #6 `feat/citizen-app` (no conflicts, but needs your decision first)

This is the frontend and mobile PR. Its one backend commit is already in #7, so
merging it adds no backend change. Two things to decide before merging:

* It adds 10 PNG screenshots under `docs/citizen-app-screenshots/`. That goes against
  the rule of keeping images out of git; they could be removed from the PR, or kept on
  purpose as documentation.
* It changes `docker-compose.yml`.

```
timeout 300 python -m pytest -q tests/integration/test_my_reports.py
```

### After the last step

```
python scripts/export_openapi.py && git diff --stat docs/openapi.json
timeout 300 python -m pytest -q tests/unit
```

## Why this order

* The stacked chain (#7 → #8 → #9 → #12) goes first, oldest first, so each merge only
  adds its own changes and the migrations land in order (0011 then 0012).
* The independent PRs follow, smallest conflict surface first. Putting #13 and #14
  first instead was also tried; it moved the same conflicts to other steps (#9 then
  conflicted on `rules.py`, and #10 and #11 on `docs/api-changes.md` and
  `config.py`), so no order avoids them. The order above has them in only two steps.
* #6 goes last because it needs a decision and changes no backend code.
