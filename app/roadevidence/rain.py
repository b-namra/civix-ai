"""Rain that has fallen on a road stretch, summed over the windows in ``rules.Params``.

The risk table's index ignores rain, so the rules scale it by how much rain has
actually accumulated (``rules.rain_scale``). With no rain source, or no rain, the
risk table has no effect at all.

Live routing uses :class:`SqlRainSource`, fed by the rain-ingest job
(``app/rain``). Replay uses :class:`RainLedger`, filled from its RAINFALL events.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol

from sqlalchemy import select

from app.infrastructure.config import settings
from app.rain.grid import cell_id_for
from app.roadevidence.models import RainCellTotal, RainFeedStatus
from app.roadevidence.rules import DEFAULT_PARAMS, Params, RainTotals

logger = logging.getLogger(__name__)


class RainSource(Protocol):
    async def totals(
        self, stretch_id: str, now: datetime, params: Params = DEFAULT_PARAMS
    ) -> RainTotals | None: ...

    async def wet_stretches(self, now: datetime, params: Params = DEFAULT_PARAMS) -> list[str]:
        """Stretches with any rain in the long window, so routing re-assesses them."""
        ...


class NoRainSource:
    """No rain information: the risk table has no effect."""

    async def totals(
        self, stretch_id: str, now: datetime, params: Params = DEFAULT_PARAMS
    ) -> RainTotals | None:
        return None

    async def wet_stretches(self, now: datetime, params: Params = DEFAULT_PARAMS) -> list[str]:
        return []


@dataclass(frozen=True)
class RainSpell:
    """Rain at a steady rate on a stretch from ``start`` until ``end`` (None: no end yet)."""

    start: datetime
    end: datetime | None
    mm_per_hour: float


class RainLedger:
    """Rain rates per stretch over time. A new rate on a stretch ends the previous one.

    ``totals`` integrates the rate over the last ``rain_short_window`` and
    ``rain_long_window`` before ``now``, so 10 mm/h for 30 minutes is 5 mm.
    """

    def __init__(self) -> None:
        self._spells: dict[str, list[RainSpell]] = {}

    def set_rate(
        self, stretch_id: str, at: datetime, mm_per_hour: float, until: datetime | None = None
    ) -> None:
        spells = self._spells.setdefault(stretch_id, [])
        if spells and (spells[-1].end is None or spells[-1].end > at):
            last = spells[-1]
            spells[-1] = RainSpell(last.start, at, last.mm_per_hour)
        spells.append(RainSpell(at, until, max(0.0, mm_per_hour)))

    def accumulated(self, stretch_id: str, start: datetime, end: datetime) -> float:
        """Millimetres that fell on the stretch between ``start`` and ``end``."""
        total = 0.0
        for spell in self._spells.get(stretch_id, []):
            spell_end = end if spell.end is None else min(spell.end, end)
            overlap = spell_end - max(spell.start, start)
            if overlap > timedelta(0):
                total += spell.mm_per_hour * overlap.total_seconds() / 3600
        return total

    async def totals(
        self, stretch_id: str, now: datetime, params: Params = DEFAULT_PARAMS
    ) -> RainTotals | None:
        if stretch_id not in self._spells:
            return None
        return RainTotals(
            short_mm=self.accumulated(stretch_id, now - params.rain_short_window, now),
            long_mm=self.accumulated(stretch_id, now - params.rain_long_window, now),
        )

    async def wet_stretches(self, now: datetime, params: Params = DEFAULT_PARAMS) -> list[str]:
        return sorted(
            stretch
            for stretch in self._spells
            if self.accumulated(stretch, now - params.rain_long_window, now) > 0
        )


Locate = Callable[[str], Awaitable[tuple[float, float] | None]]


class SqlRainSource:
    """Live rain: the rain-ingest job's totals for the grid cell under each stretch.

    If the last fetch failed, or the last good one is older than
    ``settings.rain_feed_max_age_minutes``, every answer says the feed is
    unavailable, and the rules then give the risk table no effect.
    """

    def __init__(
        self,
        session_factory: Callable[[], Any],
        locate: Locate,
        *,
        refresh_seconds: float = 60.0,
    ) -> None:
        self.session_factory = session_factory
        self.locate = locate
        self.refresh_seconds = refresh_seconds
        self._loaded_at = -1e9
        self._cells: dict[str, RainTotals] = {}
        self._ok = False
        self._last_success: datetime | None = None
        self._lock = asyncio.Lock()

    async def _load(self) -> None:
        if time.monotonic() - self._loaded_at < self.refresh_seconds:
            return
        async with self._lock:
            if time.monotonic() - self._loaded_at < self.refresh_seconds:
                return
            try:
                async with self.session_factory() as db:
                    status = await db.get(RainFeedStatus, 1)
                    rows = (await db.execute(select(RainCellTotal))).scalars().all()
            except Exception as exc:  # the database is the feed's store: down means no rain
                logger.warning("Rain totals unavailable: %s", exc)
                self._ok, self._cells = False, {}
            else:
                self._ok = bool(status and status.ok)
                self._last_success = status.last_success_at if status else None
                self._cells = {r.cell_id: RainTotals(r.mm_short, r.mm_long) for r in rows}
            self._loaded_at = time.monotonic()

    def available(self, now: datetime) -> bool:
        if not self._ok or self._last_success is None:
            return False
        return now - self._last_success <= timedelta(minutes=settings.rain_feed_max_age_minutes)

    async def totals(
        self, stretch_id: str, now: datetime, params: Params = DEFAULT_PARAMS
    ) -> RainTotals | None:
        await self._load()
        if not self.available(now):
            return RainTotals(0.0, 0.0, available=False)
        where = await self.locate(stretch_id)
        cell = cell_id_for(*where) if where else None
        if cell is None or cell not in self._cells:
            return RainTotals(0.0, 0.0, available=False)
        return self._cells[cell]

    async def wet_stretches(self, now: datetime, params: Params = DEFAULT_PARAMS) -> list[str]:
        return []  # the board asks the risk table for candidates instead

    async def status(self, now: datetime) -> dict[str, Any]:
        await self._load()
        wet = sum(1 for t in self._cells.values() if t.short_mm > 0 or t.long_mm > 0)
        return {
            "available": self.available(now),
            "last_success_at": self._last_success,
            "cells": len(self._cells),
            "wet_cells": wet,
        }
