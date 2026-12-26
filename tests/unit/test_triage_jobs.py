"""The suggested-priority job is scheduled, and runs straight after photo results."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

pytestmark = pytest.mark.timeout(20)


def test_the_job_is_on_the_beat_schedule() -> None:
    import app.celery_entry  # noqa: F401
    from app.worker import celery_app

    entry = celery_app.conf.beat_schedule["suggest-priority"]
    assert entry["task"] == "civix.suggest_priority"


@pytest.mark.asyncio
@pytest.mark.parametrize(("assessed", "runs"), [(2, 1), (0, 0)])
async def test_photo_results_score_incidents_at_once(
    monkeypatch: pytest.MonkeyPatch, assessed: int, runs: int
) -> None:
    from app.photoai import worker
    from app.photoai.jobs import Outcome
    from app.triage import suggest

    calls: list[Any] = []

    async def fake_assess(*args: Any, **kwargs: Any) -> Outcome:
        return Outcome(assessed=assessed)

    async def fake_refresh(factory: Any, now: Any = None) -> int:
        calls.append(factory)
        return 1

    monkeypatch.setattr(worker, "load_detector", lambda: SimpleNamespace(detector=object()))
    monkeypatch.setattr(worker, "assess_pending", fake_assess)
    monkeypatch.setattr(suggest, "refresh_with", fake_refresh)
    outcome = await worker.run_once()
    assert outcome is not None and outcome.assessed == assessed
    assert len(calls) == runs
