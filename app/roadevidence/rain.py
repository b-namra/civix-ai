"""Rain that has fallen on a road stretch, summed over the windows in ``rules.Params``.

The risk table's index ignores rain, so the rules scale it by how much rain has
actually accumulated (``rules.rain_scale``). With no rain source, or no rain, the
risk table has no effect at all.

Live routing has no rain feed wired in yet, so it uses :class:`NoRainSource`.
Replay uses :class:`RainLedger`, filled from its RAINFALL events.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

from app.roadevidence.rules import DEFAULT_PARAMS, Params, RainTotals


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
