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

Files may be gzip-compressed (``.csv.gz``, ``.json.gz``).

**Two kinds of id.** A row's ``road_stretch_id`` is either a routing stretch id
(``st-…``, as imported by ``scripts/build_kathmandu_routing_data.py``) or an
OpenStreetMap way id with a part number (``<way id>-<k>``), as in the passability
model's ``road_stretch_risk.csv.gz`` (``ml/passability-public``), whose contract says
only the way id is stable. For way ids, a routing stretch takes the **highest-risk
assessed part of the OSM ways it was built from** (with that part's confidence): the
file has no geometry, so a part can't be matched to a smaller piece of road. This is
a way-level approximation, and errs towards showing a stretch as flood-prone.

**Static tables.** A file without an ``assessed_at`` column is a fixed ranking (the
passability model ranks terrain, which doesn't change by the hour): its rows don't
fade with time. Rows with ``assessed_at`` age as ``rules.Params`` says.

Load a file into the table::

    python -m app.roadevidence.risk_table road_risk.csv      # or .json
"""

from __future__ import annotations

import csv
import gzip
import io
import json
import math
import re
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


#: ``<OSM way id>-<part>``: the passability model's stand-in ids.
WAY_PART_ID = re.compile(r"^(\d+)-(\d+)$")


def _text(path: Path) -> tuple[str, str]:
    """The file's text and its real type (``.csv`` or ``.json``), unzipping ``.gz``."""
    suffixes = [s.lower() for s in path.suffixes]
    raw = path.read_bytes()
    if suffixes and suffixes[-1] == ".gz":
        raw = gzip.decompress(raw)
        suffixes = suffixes[:-1]
    kind = suffixes[-1] if suffixes else ""
    return raw.decode("utf-8-sig"), kind


def read_table(path: str | Path) -> tuple[list[RiskReading], bool]:
    """Readings, and whether the file gives ``assessed_at`` (False: a static ranking)."""
    path = Path(path)
    text, kind = _text(path)
    if kind == ".csv":
        reader = csv.DictReader(io.StringIO(text, newline=""))
        timed = "assessed_at" in (reader.fieldnames or [])
        return parse_rows(reader), timed
    if kind == ".json":
        data = json.loads(text)
        if not isinstance(data, list) or not all(isinstance(row, dict) for row in data):
            raise RiskTableError(["the JSON file must be a list of objects"])
        return parse_rows(data), any("assessed_at" in row for row in data)
    raise RiskTableError([f"unsupported file type {kind!r}; use .csv or .json (optionally .gz)"])


def read_file(path: str | Path) -> list[RiskReading]:
    """Read a ``.csv`` (with a header row) or ``.json`` (a list of objects) file."""
    return read_table(path)[0]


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


class WayIndex(Protocol):
    """Which OSM ways a routing stretch was built from, and the reverse."""

    async def ways(self, stretch_id: str) -> tuple[int, ...]: ...

    async def stretches(self, way_id: int) -> list[str]: ...


class FileRiskSource:
    """Reads a file, and reads it again whenever the file changes.

    ``ways`` maps routing stretches to OSM ways; it is needed when the file is keyed
    by ``<way id>-<part>`` (otherwise no stretch would match).
    """

    def __init__(self, path: str | Path, ways: WayIndex | None = None) -> None:
        self.path = Path(path)
        self.ways = ways
        self._mtime: float | None = None
        self._by_stretch: dict[str, RiskReading] = {}
        self._by_way: dict[int, RiskReading] = {}
        self.static = False
        self.way_keyed = False
        self.rows = 0
        self.assessed_rows = 0
        self.loaded_at: datetime | None = None

    def _refresh(self) -> None:
        mtime = self.path.stat().st_mtime
        if mtime == self._mtime:
            return
        readings, timed = read_table(self.path)
        newest: dict[str, RiskReading] = {}
        for reading in readings:
            known = newest.get(reading.road_stretch_id)
            if known is None or reading.assessed_at > known.assessed_at:
                newest[reading.road_stretch_id] = reading
        way_keyed = bool(newest) and all(WAY_PART_ID.match(key) for key in newest)
        by_way: dict[int, RiskReading] = {}
        if way_keyed:
            for key, reading in newest.items():
                match = WAY_PART_ID.match(key)
                assert match is not None
                way = int(match.group(1))
                known = by_way.get(way)
                if known is None or _rank(reading) > _rank(known):
                    by_way[way] = reading
        self._by_stretch, self._by_way, self._mtime = newest, by_way, mtime
        self.static, self.way_keyed = not timed, way_keyed
        self.rows = len(readings)
        self.assessed_rows = sum(1 for r in newest.values() if r.assessed)
        self.loaded_at = datetime.now(UTC)

    def load(self) -> dict[str, Any]:
        """Read the file now (at startup) and say what was found."""
        self._refresh()
        return self.status()

    def status(self) -> dict[str, Any]:
        return {
            "file": self.path.name,
            "rows": self.rows,
            "assessed_rows": self.assessed_rows,
            "id_scheme": "osm_way_part" if self.way_keyed else "routing_stretch",
            "static": self.static,
            "loaded_at": self.loaded_at.isoformat() if self.loaded_at else None,
        }

    def _now(self, reading: RiskReading) -> RiskReading:
        """A static ranking doesn't fade: it is as current as the moment it is read."""
        if not self.static:
            return reading
        return RiskReading(
            road_stretch_id=reading.road_stretch_id,
            risk=reading.risk,
            confidence=reading.confidence,
            assessed_at=datetime.now(UTC),
            assessed=reading.assessed,
        )

    async def latest(self, stretch_id: str) -> RiskReading | None:
        self._refresh()
        if not self.way_keyed:
            found = self._by_stretch.get(stretch_id)
            return self._now(found) if found else None
        if self.ways is None:
            return None
        parts = [self._by_way[w] for w in await self.ways.ways(stretch_id) if w in self._by_way]
        if not parts:
            return None
        best = max(parts, key=_rank)
        return self._now(
            RiskReading(
                road_stretch_id=stretch_id,
                risk=best.risk,
                confidence=best.confidence,
                assessed_at=best.assessed_at,
                assessed=best.assessed,
            )
        )

    async def candidates(self, params: Params) -> list[str]:
        """Stretches whose newest row could matter on its own when it rains."""
        self._refresh()
        if not self.way_keyed:
            return sorted(s for s, r in self._by_stretch.items() if strong_enough(r, params))
        if self.ways is None:
            return []
        found: set[str] = set()
        for way, reading in self._by_way.items():
            if strong_enough(reading, params):
                found.update(await self.ways.stretches(way))
        return sorted(found)


def _rank(reading: RiskReading) -> tuple[bool, float]:
    """Assessed parts first, then the highest risk."""
    return (reading.assessed, reading.risk if reading.assessed else -1.0)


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

    async def latest_many(self) -> dict[str, RiskReading]:
        """The newest reading of every stretch, in one query (not one query per stretch)."""
        query = (
            select(RoadStretchRisk)
            .distinct(RoadStretchRisk.road_stretch_id)
            .order_by(RoadStretchRisk.road_stretch_id, RoadStretchRisk.assessed_at.desc())
        )
        async with self.session_factory() as db:
            rows = (await db.execute(query)).scalars().all()
        return {
            row.road_stretch_id: RiskReading(
                row.road_stretch_id, row.risk, row.confidence, row.assessed, row.assessed_at
            )
            for row in rows
        }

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
