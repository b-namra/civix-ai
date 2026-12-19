"""Phone push: only an interface for now, with a "log" and an "off" implementation.

No provider (Expo, FCM, APNs) is wired in. A real one implements ``PushDelivery``
and is chosen in ``push_delivery()``; nothing else changes.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.infrastructure.config import settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PushMessage:
    user_id: str
    alert_id: str
    title_en: str
    title_ne: str
    body_en: str
    body_ne: str
    data: dict[str, Any] = field(default_factory=dict)


class PushDelivery(Protocol):
    #: Stored on the alert as ``push_status`` when a send succeeds.
    name: str

    async def send(self, message: PushMessage) -> str:
        """Send one push; return the status to store (e.g. ``LOGGED``)."""
        ...


class NoPush:
    """Phone push is off."""

    name = "none"

    async def send(self, message: PushMessage) -> str:
        return "DISABLED"


class LogPush:
    """Writes each push to the log instead of sending it. For development and tests."""

    name = "log"

    def __init__(self) -> None:
        self.sent: list[PushMessage] = []

    async def send(self, message: PushMessage) -> str:
        self.sent.append(message)
        logger.info("Push (log only): alert %s for user %s", message.alert_id, message.user_id)
        return "LOGGED"


def push_delivery() -> PushDelivery:
    if settings.alerts_push_provider == "log":
        return LogPush()
    return NoPush()
