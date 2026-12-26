"""Alert subscriptions and the alerts sent to each person. Created by migration 0012."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.base import Base


class AlertSubscription(Base):
    """A saved area (a circle) or a planned trip that a signed-in person follows."""

    __tablename__ = "alert_subscriptions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    #: AREA, TRIP (a live trip) or PLANNED (a trip taken at a usual time; see planned.py).
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    center_lat: Mapped[float | None] = mapped_column(Float)
    center_lon: Mapped[float | None] = mapped_column(Float)
    radius_m: Mapped[float | None] = mapped_column(Float)
    #: The live trip this follows (TRIP only). The stretches are copied below, so the
    #: subscription outlives the trip in the trip store.
    trip_id: Mapped[str | None] = mapped_column(String(64), index=True)
    #: The road stretches it covers, worked out when it was saved.
    stretch_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    #: The rain grid cells it covers.
    rain_cells: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    #: Which rain windows are over their threshold now: {"short": bool, "long": bool}.
    rain_state: Mapped[dict[str, bool]] = mapped_column(JSONB, nullable=False, default=dict)
    #: PLANNED only: origin, destination, vehicle, mode, departs_at ("HH:MM" local),
    #: days (0 is Monday), before_minutes, after_minutes, and the normal route's
    #: normal_duration_seconds and normal_distance_m.
    plan: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class UserAlert(Base):
    """One alert for one person. Kept for the in-app list whether or not it was sent."""

    __tablename__ = "user_alerts"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    subscription_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("alert_subscriptions.id", ondelete="SET NULL")
    )
    #: ROAD_STATUS or RAIN.
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    #: Same news, same person: no second alert within the quiet period.
    dedupe_key: Mapped[str] = mapped_column(String(160), nullable=False)
    stretch_id: Mapped[str | None] = mapped_column(String(160))
    #: CLOSED or LIKELY_BLOCKED for road alerts.
    status: Mapped[str | None] = mapped_column(String(16))
    #: OFFICIAL, CITIZEN_REPORTS or RAIN_HEURISTIC: who the news comes from.
    source: Mapped[str] = mapped_column(String(24), nullable=False)
    title_en: Mapped[str] = mapped_column(Text, nullable=False)
    title_ne: Mapped[str] = mapped_column(Text, nullable=False)
    body_en: Mapped[str] = mapped_column(Text, nullable=False)
    body_ne: Mapped[str] = mapped_column(Text, nullable=False)
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    #: DELIVERED (sent live and to the phone interface) or RATE_LIMITED (listed only).
    delivery: Mapped[str] = mapped_column(String(16), nullable=False)
    #: What the phone push interface did: DISABLED, LOGGED, or a provider's answer later.
    push_status: Mapped[str | None] = mapped_column(String(24))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("ix_user_alerts_user_created", "user_id", "created_at"),
        Index("ix_user_alerts_user_key", "user_id", "dedupe_key", "created_at"),
    )


class AlertCursor(Base):
    """How far the alert job has read each source, so a restart doesn't resend."""

    __tablename__ = "alert_cursors"

    name: Mapped[str] = mapped_column(String(32), primary_key=True)
    position: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    #: Changes already handled that the next run re-reads (it starts a little before
    #: ``position``), so a change held back by the quiet period is never sent later.
    seen: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)


class PushDevice(Base):
    """A phone that gets push alerts: an Expo push token, registered by its owner."""

    __tablename__ = "push_devices"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    #: The Expo push token. Never logged; answers show only its last four characters.
    token: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    platform: Mapped[str] = mapped_column(String(16), nullable=False, default="unknown")
    #: Which language the alert text is sent in: en or ne.
    language: Mapped[str] = mapped_column(String(2), nullable=False, default="en")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
