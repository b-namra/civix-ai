"""Telling the people who reported a problem what became of it.

A reporter gets a ``REPORT_UPDATE`` alert in the app (and on the phone, unless they
turned report updates or push off, or it is their quiet hours) when the office adds
a note for them, or rejects the problem with a reason. It goes through the same
writer as road alerts, so the hourly limit and the person's settings apply.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.alerts import templates
from app.alerts.engine import AlertWriter
from app.alerts.live import get_hub
from app.alerts.push import PushDelivery, push_delivery
from app.domain.core_models import IncidentObservation
from app.domain.models import Incident, Observation
from app.infrastructure.database import get_session_factory
from app.roadevidence.rules import DEFAULT_PARAMS

SOURCE = "MUNICIPALITY"
KIND = "REPORT_UPDATE"


@dataclass(frozen=True)
class Reporter:
    user_id: uuid.UUID
    id: uuid.UUID | None = None
    trip_id: Any = None


async def reporters(session: AsyncSession, incident_id: uuid.UUID) -> list[uuid.UUID]:
    """Everyone whose report belongs to this incident, once each."""
    linked = select(IncidentObservation.observation_id).where(
        IncidentObservation.incident_id == incident_id
    )
    rows = await session.execute(
        select(Observation.submitting_user_id)
        .where(
            Observation.submitting_user_id.is_not(None),
            or_(Observation.incident_id == incident_id, Observation.id.in_(linked)),
        )
        .distinct()
    )
    return sorted((u for u in rows.scalars() if u is not None), key=str)


@dataclass
class ReportNotifier:
    """Push and the live stream, for alerts written inside a request."""

    push: PushDelivery
    publish: Callable[[dict[str, Any]], Awaitable[None]] | None

    def writer(self, session: AsyncSession, now: datetime | None = None) -> AlertWriter:
        return AlertWriter(
            session, now or datetime.now(UTC), DEFAULT_PARAMS, self.push, self.publish
        )


def get_report_notifier() -> ReportNotifier:
    """FastAPI dependency; tests override it."""
    return ReportNotifier(push_delivery(get_session_factory()), get_hub().publish)


async def notify(
    writer: AlertWriter,
    session: AsyncSession,
    incident: Incident,
    *,
    event_id: uuid.UUID,
    what: str,
    text: templates.AlertText,
    skip: uuid.UUID | None = None,
) -> int:
    """File one alert per reporter (not ``skip``); return how many were filed."""
    filed = 0
    for user_id in await reporters(session, incident.id):
        if user_id == skip:
            continue
        alert = await writer.add(
            Reporter(user_id),
            kind=KIND,
            key=f"report:{incident.id}:{event_id}",
            text=text,
            source=SOURCE,
            status=incident.status.value,
            data={"incident_id": str(incident.id), "event_id": str(event_id), "update": what},
        )
        filed += alert is not None
    return filed


def note_text(note: str) -> templates.AlertText:
    return templates.AlertText(
        title_en="Update on your report",
        title_ne="तपाईंको रिपोर्टबारे नयाँ जानकारी",
        body_en=note,
        body_ne=note,
    )


def rejected_text(reason_en: str, reason_ne: str | None = None) -> templates.AlertText:
    return templates.AlertText(
        title_en="Your report was closed",
        title_ne="तपाईंको रिपोर्ट बन्द गरियो",
        body_en=f"The office closed it without action. Reason: {reason_en}",
        body_ne=f"कार्यालयले काम नगरी बन्द गर्‍यो। कारण: {reason_ne or reason_en}",
    )
