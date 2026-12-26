"""The Celery app the worker runs: ``app.worker``'s app plus the rain, photo AI and alert jobs.

celery -A app.celery_entry.celery_app worker --beat
"""

from __future__ import annotations

import app.alerts.worker  # noqa: F401  (adds civix.scan_alerts)
import app.photoai.worker  # noqa: F401  (adds civix.assess_photos)
import app.rain.worker  # noqa: F401  (adds civix.ingest_rain)
import app.triage.worker  # noqa: F401  (adds civix.suggest_priority)
from app.worker import celery_app

__all__ = ["celery_app"]
