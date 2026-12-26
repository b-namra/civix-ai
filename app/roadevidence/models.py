"""Tables for road evidence. Created by migration ``0008_road_evidence``."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.base import Base


class RoadEvidenceItem(Base):
    """A citizen report or a photo-model result about one road stretch. Append-only."""

    __tablename__ = "road_evidence_items"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    road_stretch_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    #: CITIZEN_REPORT or PHOTO_MODEL. Official closures live in ``road_updates``.
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    condition: Mapped[str] = mapped_column(String(32), nullable=False)
    #: Set only when the request carried a valid session. NULL means anonymous.
    reporter_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    #: Model confidence for PHOTO_MODEL; always NULL for citizens (the server decides weight).
    confidence: Mapped[float | None] = mapped_column(Float)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    media_reference: Mapped[str | None] = mapped_column(String(1024))
    notes: Mapped[str | None] = mapped_column(Text)
    #: Keyed hashes (HMAC-SHA256) of the network address and device id. Never the raw values.
    source_hash: Mapped[str | None] = mapped_column(String(64))
    device_hash: Mapped[str | None] = mapped_column(String(64))
    #: When the reporter's account was created, so new accounts can count for less.
    reporter_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: The citizen observation this report came from, if it came from one.
    observation_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        Index("ix_road_evidence_items_stretch_time", "road_stretch_id", "observed_at"),
    )


class RoadAssessmentRow(Base):
    """What the rules concluded about a stretch, with the reasons. Append-only."""

    __tablename__ = "road_assessments"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    road_stretch_id: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    reasons: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    inputs: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (Index("ix_road_assessments_stretch_time", "road_stretch_id", "computed_at"),)


class RoadStretchRisk(Base):
    """Risk of a stretch, produced elsewhere (a model, a study, a spreadsheet) and loaded here."""

    __tablename__ = "road_stretch_risk"

    road_stretch_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    #: When the row was produced.
    assessed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    #: False when the model did not assess the stretch; such a row carries no signal.
    assessed: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    #: A relative percentile index between 0 and 1. Not a probability.
    risk: Mapped[float] = mapped_column(Float, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    #: Where the numbers came from (file name, model run id). Informational.
    source: Mapped[str | None] = mapped_column(String(255))


class RainCellTotal(Base):
    """Rain accumulated over a grid cell of the valley, from the rain-ingest job."""

    __tablename__ = "rain_cell_totals"

    cell_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    #: Millimetres in the short and long windows (rules.Params), ending at ``window_end``.
    mm_short: Mapped[float] = mapped_column(Float, nullable=False)
    mm_long: Mapped[float] = mapped_column(Float, nullable=False)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    source: Mapped[str] = mapped_column(String(64), nullable=False)


class RainFeedStatus(Base):
    """One row: did the last rain fetch work? Routing uses no rain when it did not."""

    __tablename__ = "rain_feed_status"

    id: Mapped[int] = mapped_column(primary_key=True)
    ok: Mapped[bool] = mapped_column(Boolean, nullable=False)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(64), nullable=False)


class RoadClearance(Base):
    """Staff checked a stretch and found it clear. Created by ``0018_road_clearances``.

    While it lasts, reports from before the check are not counted and the risk table
    is not used; reports after it still count. Official closures still win.
    """

    __tablename__ = "road_clearances"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    municipality_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("municipalities.id", ondelete="RESTRICT")
    )
    road_stretch_id: Mapped[str] = mapped_column(String(128), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    end_reason: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (Index("ix_road_clearances_stretch_expiry", "road_stretch_id", "expires_at"),)
