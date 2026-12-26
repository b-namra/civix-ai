"""Ask the worker to look at report photos now, instead of at its next 30 s run.

The API calls this after a report with uploaded photos is saved, and after a photo of
an existing report finishes uploading. It only queues the existing
``civix.assess_photos`` job; the job claims each photo, so running it early, or twice,
never analyses a photo twice. The timer stays as the backup: if the queue can't be
reached, nothing fails and the photo is looked at on the next timer run.
"""

from __future__ import annotations

import logging
import threading
from functools import lru_cache
from typing import Any

from app.infrastructure.config import settings

logger = logging.getLogger(__name__)

TASK = "civix.assess_photos"


@lru_cache(maxsize=1)
def _client() -> Any:
    """A sender for the worker's queue. The worker's own app is not imported here."""
    from celery import Celery

    client = Celery("civix", broker=settings.redis_url)
    client.conf.broker_connection_timeout = 2
    client.conf.broker_connection_retry = False
    return client


def _send() -> None:
    try:
        _client().send_task(TASK, retry=False, ignore_result=True)
    except Exception as exc:  # the queue is down: the timer picks the photo up
        logger.warning("Could not start the photo check now (%s); the timer will", exc)


def request_photo_check() -> None:
    """Queue the photo job now, without waiting for the queue. Does nothing when photo
    AI is off."""
    if not settings.civix_damage_model:
        return
    threading.Thread(target=_send, name="photo-check", daemon=True).start()


__all__ = ["TASK", "request_photo_check"]
