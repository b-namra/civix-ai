"""Phone push: an interface with "off", "log" and Expo implementations.

``push_delivery()`` picks one from ``CIVIX_PUSH`` (or ``ALERTS_PUSH_PROVIDER``):
``none`` (default), ``log`` or ``expo``. The Expo provider sends to the devices each
person registered (``POST /alerts/devices``) through Expo's push service and removes
a device Expo says is no longer registered. Device tokens are never written to the
log: only a count, or the token's last four characters.
"""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

import httpx
from sqlalchemy import delete, select

from app.infrastructure.config import settings

logger = logging.getLogger(__name__)

#: What an Expo push token looks like (``ExponentPushToken[...]`` or ``ExpoPushToken[...]``).
EXPO_TOKEN = re.compile(r"^Expo(nent)?PushToken\[[A-Za-z0-9_\-]{10,200}\]$")
#: Expo takes at most 100 messages per request.
EXPO_BATCH = 100


def mask(token: str) -> str:
    """A token as it may appear in logs and answers: its last four characters only."""
    return f"…{token[-5:-1]}" if len(token) > 8 else "…"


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


class ExpoPush:
    """Sends through Expo's push service to the person's registered devices.

    Statuses stored on the alert: ``SENT`` (Expo accepted it for at least one
    device), ``NO_DEVICE`` (the person registered none), ``FAILED`` (Expo refused it
    for every device, or could not be reached). A device whose ticket says
    ``DeviceNotRegistered`` is deleted. Expo's later delivery receipts are not read
    yet, so a device that stops working after Expo accepts a message is removed only
    on the next send.
    """

    name = "expo"

    def __init__(
        self,
        session_factory: Callable[[], Any],
        *,
        client: httpx.AsyncClient | None = None,
        url: str | None = None,
        access_token: str | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.client = client
        self.url = url or settings.expo_push_url
        self.access_token = access_token if access_token is not None else settings.expo_access_token

    async def send(self, message: PushMessage) -> str:
        from app.alerts.models import PushDevice

        async with self.session_factory() as db:
            devices = (
                (
                    await db.execute(
                        select(PushDevice).where(PushDevice.user_id == uuid.UUID(message.user_id))
                    )
                )
                .scalars()
                .all()
            )
            if not devices:
                return "NO_DEVICE"
            tickets: list[dict[str, Any]] = []
            try:
                for start in range(0, len(devices), EXPO_BATCH):
                    batch = devices[start : start + EXPO_BATCH]
                    tickets += await self._post([self._payload(d, message) for d in batch])
            except (httpx.HTTPError, ValueError) as exc:
                logger.warning(
                    "Expo push failed for alert %s (%d devices): %s",
                    message.alert_id,
                    len(devices),
                    type(exc).__name__,
                )
                return "FAILED"
            gone: list[uuid.UUID] = []
            ok = 0
            for device, ticket in zip(devices, tickets, strict=False):
                if ticket.get("status") == "ok":
                    ok += 1
                    device.last_sent_at = datetime.now(UTC)
                    continue
                error = (ticket.get("details") or {}).get("error")
                if error == "DeviceNotRegistered":
                    gone.append(device.id)
                logger.info(
                    "Expo refused alert %s for device %s: %s",
                    message.alert_id,
                    mask(device.token),
                    error or "error",
                )
            if gone:
                await db.execute(delete(PushDevice).where(PushDevice.id.in_(gone)))
            await db.commit()
        return "SENT" if ok else "FAILED"

    @staticmethod
    def _payload(device: Any, message: PushMessage) -> dict[str, Any]:
        nepali = device.language == "ne"
        return {
            "to": device.token,
            "title": message.title_ne if nepali else message.title_en,
            "body": message.body_ne if nepali else message.body_en,
            "sound": "default",
            "priority": "high",
            "data": {"alert_id": message.alert_id, **message.data},
        }

    async def _post(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if self.access_token:
            headers["Authorization"] = f"Bearer {self.access_token}"
        if self.client is not None:
            response = await self.client.post(self.url, json=messages, headers=headers)
        else:
            async with httpx.AsyncClient(timeout=settings.expo_timeout_seconds) as client:
                response = await client.post(self.url, json=messages, headers=headers)
        response.raise_for_status()
        tickets = response.json().get("data")
        if not isinstance(tickets, list) or len(tickets) != len(messages):
            raise ValueError("Expo answered with an unexpected number of tickets")
        return tickets


def provider_name() -> str:
    return settings.civix_push or settings.alerts_push_provider


def push_delivery(session_factory: Callable[[], Any] | None = None) -> PushDelivery:
    name = provider_name()
    if name == "log":
        return LogPush()
    if name == "expo":
        if session_factory is None:
            raise ValueError("The Expo push provider needs a database session factory")
        return ExpoPush(session_factory)
    return NoPush()
