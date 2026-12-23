"""Rule values an administrator may change, stored by version in ``rule_sets``.

Only the values in :data:`EDITABLE` can change, each within its bounds. The safety
caps stay fixed in code: two independent citizens for LIKELY_BLOCKED, the photo cap,
the risk-table caps, and the most a reported verdict can slow a road. The newest
version applies to the defaults in ``rules.Params``; with none stored, the defaults
are in force. All values are first guesses, not calibrated.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Integer, Text, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.base import Base
from app.roadevidence.rules import DEFAULT_PARAMS, Params


class RuleSet(Base):
    """One saved version of the changed values. Created by ``0020_rule_sets``."""

    __tablename__ = "rule_sets"

    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    values: Mapped[dict[str, Any]] = mapped_column("values", JSONB, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


@dataclass(frozen=True)
class Editable:
    unit: str  # minutes, hours, share, factor, metres, count
    low: float
    high: float
    text: str


EDITABLE: dict[str, Editable] = {
    "citizen_half_life": Editable(
        "minutes", 15, 360, "A citizen report's weight halves after this."
    ),
    "photo_half_life": Editable("minutes", 15, 360, "A photo result's weight halves after this."),
    "max_age": Editable("hours", 1, 24, "Reports older than this are ignored."),
    "block_threshold": Editable("share", 0.3, 0.9, "Combined weight needed for LIKELY_BLOCKED."),
    "caution_threshold": Editable("share", 0.1, 0.6, "Combined weight needed for CAUTION."),
    "new_account_age": Editable("hours", 0, 336, "Accounts younger than this count for less."),
    "new_account_factor": Editable("share", 0.0, 1.0, "How much a young account counts."),
    "likely_blocked_time_factor": Editable(
        "factor", 1.0, 4.0, "How much LIKELY_BLOCKED slows a road."
    ),
    "caution_time_factor": Editable("factor", 1.0, 2.0, "How much CAUTION slows a road."),
    "report_snap_max_m": Editable("metres", 10, 100, "Furthest a report may be from its road."),
    "alert_quiet_period": Editable(
        "minutes", 15, 1440, "Same news to the same person not repeated within this."
    ),
    "alert_user_hourly_limit": Editable(
        "count", 1, 30, "Alerts per person per hour sent live or by push."
    ),
}
FIXED = (
    "min_independent_blockers",
    "photo_cap",
    "risk_cap",
    "risk_confidence_cap",
    "max_reported_time_factor",
)


class RuleError(ValueError):
    pass


def _to_param(name: str, value: float) -> Any:
    unit = EDITABLE[name].unit
    if unit == "minutes":
        return timedelta(minutes=value)
    if unit == "hours":
        return timedelta(hours=value)
    if unit == "count":
        return int(value)
    return float(value)


def _from_param(name: str, value: Any) -> float:
    if isinstance(value, timedelta):
        seconds = value.total_seconds()
        return seconds / 60 if EDITABLE[name].unit == "minutes" else seconds / 3600
    return float(value)


def check(values: dict[str, Any]) -> dict[str, float]:
    """Validate changed values; raise :class:`RuleError` naming every problem."""
    problems = []
    clean: dict[str, float] = {}
    for name, value in values.items():
        rule = EDITABLE.get(name)
        if rule is None:
            problems.append(f"{name} can't be changed")
            continue
        if isinstance(value, bool) or not isinstance(value, int | float):
            problems.append(f"{name} must be a number")
            continue
        if not rule.low <= float(value) <= rule.high:
            problems.append(f"{name} must be between {rule.low} and {rule.high} {rule.unit}")
            continue
        if rule.unit == "count" and float(value) != int(value):
            problems.append(f"{name} must be a whole number")
            continue
        clean[name] = float(value)
    if not problems:
        merged = params(clean)
        if merged.caution_threshold >= merged.block_threshold:
            problems.append("caution_threshold must be below block_threshold")
        if merged.caution_time_factor > merged.likely_blocked_time_factor:
            problems.append("caution_time_factor can't exceed likely_blocked_time_factor")
        if merged.likely_blocked_time_factor > merged.max_reported_time_factor:
            problems.append("likely_blocked_time_factor can't exceed max_reported_time_factor")
    if problems:
        raise RuleError("; ".join(problems))
    return clean


def params(values: dict[str, float] | None, base: Params = DEFAULT_PARAMS) -> Params:
    changes = {name: _to_param(name, v) for name, v in (values or {}).items() if name in EDITABLE}
    return replace(base, **changes)


def describe(values: dict[str, float] | None) -> dict[str, Any]:
    """What is in force: each editable value with its default and bounds, and the fixed ones."""
    current = params(values)
    return {
        "editable": {
            name: {
                "value": round(_from_param(name, getattr(current, name)), 4),
                "default": round(_from_param(name, getattr(DEFAULT_PARAMS, name)), 4),
                "unit": rule.unit,
                "min": rule.low,
                "max": rule.high,
                "changed": name in (values or {}),
                "description": rule.text,
            }
            for name, rule in EDITABLE.items()
        },
        "fixed": {name: getattr(DEFAULT_PARAMS, name) for name in FIXED},
        "note": "All values are first guesses, not calibrated against real data.",
    }


async def latest(db: Any) -> RuleSet | None:
    query = select(RuleSet).order_by(RuleSet.version.desc()).limit(1)
    row: RuleSet | None = (await db.scalars(query)).first()
    return row


class RuleCache:
    """The rules in force, re-read at most every ``seconds``."""

    def __init__(self, session_factory: Callable[[], Any], seconds: float = 30.0) -> None:
        self.session_factory, self.seconds = session_factory, seconds
        self._value: Params = DEFAULT_PARAMS
        self._read_at = -1e9

    def forget(self) -> None:
        self._read_at = -1e9

    async def params(self) -> Params:
        if time.monotonic() - self._read_at >= self.seconds:
            async with self.session_factory() as db:
                row = await latest(db)
            self._value = params(row.values if row else None)
            self._read_at = time.monotonic()
        return self._value
