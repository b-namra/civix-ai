"""Load ``road_stretch_risk`` from a file or a table. The app holds no model code.

Whatever produces the numbers (a flood model, a study, a spreadsheet) writes
rows with these columns::

    road_stretch_id, risk, confidence, assessed[, assessed_at]

* ``risk`` is a **relative percentile index** between 0 and 1 (how this stretch
  ranks against the others), not a probability of flooding. The model behind it
  ignores rain, so the rules scale it by accumulated rain and cap its confidence
  at ``Params.risk_confidence_cap`` (0.65) whatever the file says.
* ``assessed`` is true or false. A row with ``assessed=false`` carries no
  signal; its ``risk`` and ``confidence`` may be empty.
* ``assessed_at`` is when the row was produced, as an ISO-8601 time with a time
  zone. If it is missing, the time the file is loaded is used. For older files,
  an ``assessed`` column holding a time is read as ``assessed=true`` at that time.

Load a file into the table::

    python -m app.roadevidence.risk_table road_risk.csv      # or .json
"""

from __future__ import annotations

import csv
import json
import math
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.roadevidence.models import RoadStretchRisk
from app.roadevidence.rules import Params, RiskReading

COLUMNS = ("road_stretch_id", "risk", "confidence", "assessed")
TRUE = {"true", "t", "yes", "y", "1"}
FALSE = {"false", "f", "no", "n", "0"}


class RiskTableError(ValueError):
    """The input had bad rows. ``problems`` lists every one, not just the first."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems[:5]) + (" …" if len(problems) > 5 else ""))
        self.problems = problems


def _flag(value: Any) -> bool | datetime | None:
    """True/False for a flag, a time for an old-style ``assessed`` column, else None."""
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in TRUE:
        return True
    if text in FALSE:
        return False
    try:
        return datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except ValueError:
        return None


def parse_rows(
    rows: Iterable[Mapping[str, Any]], *, loaded_at: datetime | None = None
) -> list[RiskReading]:
    """Validate rows. Raises :class:`RiskTableError` naming every bad row."""
    loaded_at = loaded_at or datetime.now(UTC)
    readings: list[RiskReading] = []
    problems: list[str] = []
    for number, row in enumerate(rows, start=1):
        stretch = str(row.get("road_stretch_id") or "").strip()
        flag = _flag(row.get("assessed")) if row.get("assessed") not in (None, "") else None
        if not stretch or flag is None:
            missing = [c for c, ok in (("road_stretch_id", stretch), ("assessed", flag)) if not ok]
            problems.append(
                f"row {number}: missing or unreadable {', '.join(missing) or 'assessed'}"
            )
            continue
        assessed = flag if isinstance(flag, bool) else True
        when: datetime | None = flag if isinstance(flag, datetime) else None
        if row.get("assessed_at") not in (None, ""):
            try:
                when = datetime.fromisoformat(
                    str(row["assessed_at"]).strip().replace("Z", "+00:00")
                )
            except ValueError:
                problems.append(f"row {number}: assessed_at is not a time")
                continue
        when = when or loaded_at
        if when.tzinfo is None:
            problems.append(f"row {number}: assessed_at needs a time zone (e.g. ...Z or +05:45)")
            continue
        if not assessed and all(row.get(c) in (None, "") for c in ("risk", "confidence")):
            risk = confidence = 0.0
        else:
            try:
                risk, confidence = float(row["risk"]), float(row["confidence"])
            except (KeyError, TypeError, ValueError):
                problems.append(f"row {number}: risk or confidence is not readable")
                continue
        if len(stretch) > 128:
            problems.append(f"row {number}: road_stretch_id must be 1-128 characters")
        elif not all(math.isfinite(v) and 0.0 <= v <= 1.0 for v in (risk, confidence)):
            problems.append(f"row {number}: risk and confidence must be between 0 and 1")
        else:
            readings.append(RiskReading(stretch, risk, confidence, assessed, when))
    if problems:
        raise RiskTableError(problems)
    return readings


def read_file(path: str | Path) -> list[RiskReading]:
    """Read a ``.csv`` (with a header row) or ``.json`` (a list of objects) file."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".csv":
        with path.open(newline="", encoding="utf-8-sig") as handle:
            return parse_rows(csv.DictReader(handle))
    if suffix == ".json":
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, list) or not all(isinstance(row, dict) for row in data):
            raise RiskTableError(["the JSON file must be a list of objects"])
        return parse_rows(data)
    raise RiskTableError([f"unsupported file type {suffix!r}; use .csv or .json"])


class RiskSource(Protocol):
    """Where the rules get the risk of a stretch. Returns the newest reading, or None."""

    async def latest(self, stretch_id: str) -> RiskReading | None: ...


def strong_enough(reading: RiskReading, params: Params) -> bool:
    """Could this row alone reach the caution threshold in the heaviest rain?"""
    best = params.risk_cap * reading.risk * min(params.risk_confidence_cap, reading.confidence)
    return reading.assessed and best >= params.caution_threshold


class NoRiskSource:
    async def latest(self, stretch_id: str) -> RiskReading | None:
        return None

    async def candidates(self, params: Params) -> list[str]:
        return []


class FileRiskSource:
    """Reads a file, and reads it again whenever the file changes."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._mtime: float | None = None
        self._by_stretch: dict[str, RiskReading] = {}

    def _refresh(self) -> None:
        mtime = self.path.stat().st_mtime
        if mtime != self._mtime:
            newest: dict[str, RiskReading] = {}
            for reading in read_file(self.path):
                known = newest.get(reading.road_stretch_id)
                if known is None or reading.assessed_at > known.assessed_at:
                    newest[reading.road_stretch_id] = reading
            self._by_stretch, self._mtime = newest, mtime

    async def latest(self, stretch_id: str) -> RiskReading | None:
        self._refresh()
        return self._by_stretch.get(stretch_id)

    async def candidates(self, params: Params) -> list[str]:
        """Stretches whose newest row could matter on its own when it rains."""
        self._refresh()
        return sorted(s for s, r in self._by_stretch.items() if strong_enough(r, params))


class SqlRiskSource:
    """Reads the newest row per stretch from ``road_stretch_risk``."""

    #: At most this many stretches are re-assessed for rain on each routing refresh.
    MAX_CANDIDATES = 2000

    def __init__(self, session_factory: Callable[[], Any]) -> None:
        self.session_factory = session_factory

    async def candidates(self, params: Params) -> list[str]:
        """Stretches whose newest row could matter on its own when it rains."""
        newest = (
            select(RoadStretchRisk)
            .distinct(RoadStretchRisk.road_stretch_id)
            .order_by(RoadStretchRisk.road_stretch_id, RoadStretchRisk.assessed_at.desc())
            .subquery()
        )
        cap = params.risk_confidence_cap
        query = (
            select(newest.c.road_stretch_id)
            .where(
                newest.c.assessed.is_(True),
                params.risk_cap * newest.c.risk * func.least(newest.c.confidence, cap)
                >= params.caution_threshold,
            )
            .order_by(newest.c.risk.desc())
            .limit(self.MAX_CANDIDATES)
        )
        async with self.session_factory() as db:
            return sorted((await db.execute(query)).scalars().all())

    async def latest(self, stretch_id: str) -> RiskReading | None:
        async with self.session_factory() as db:
            row = (
                (
                    await db.execute(
                        select(RoadStretchRisk)
                        .where(RoadStretchRisk.road_stretch_id == stretch_id)
                        .order_by(RoadStretchRisk.assessed_at.desc())
                        .limit(1)
                    )
                )
                .scalars()
                .first()
            )
        return (
            None
            if row is None
            else RiskReading(
                row.road_stretch_id, row.risk, row.confidence, row.assessed, row.assessed_at
            )
        )


async def store_readings(
    db: AsyncSession, readings: list[RiskReading], source: str | None = None
) -> int:
    """Insert readings into ``road_stretch_risk``. A reading already stored is left alone."""
    stored = 0
    for reading in readings:
        result = await db.execute(
            insert(RoadStretchRisk)
            .values(
                road_stretch_id=reading.road_stretch_id,
                assessed_at=reading.assessed_at,
                assessed=reading.assessed,
                risk=reading.risk,
                confidence=reading.confidence,
                source=source,
            )
            .on_conflict_do_nothing()
        )
        stored += getattr(result, "rowcount", 0) or 0
    await db.commit()
    return stored


def main(argv: list[str] | None = None) -> int:
    import argparse
    import asyncio

    from app.infrastructure.database import dispose_engine, get_session_factory

    parser = argparse.ArgumentParser(description="Load road_stretch_risk from a CSV or JSON file.")
    parser.add_argument("file")
    args = parser.parse_args(argv)
    try:
        readings = read_file(args.file)
    except RiskTableError as error:
        for problem in error.problems:
            print(problem)
        return 1

    async def run() -> int:
        try:
            async with get_session_factory()() as db:
                return await store_readings(db, readings, source=Path(args.file).name)
        finally:
            await dispose_engine()

    stored = asyncio.run(run())
    print(f"{len(readings)} rows read, {stored} new rows stored")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
