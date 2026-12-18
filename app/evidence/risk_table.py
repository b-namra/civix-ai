"""Passability risk per road stretch, made outside the app.

The table has four columns and nothing else is needed:

``road_stretch_id``
    The stretch ID from the imported road network (``GET /routing/network``).
``risk``
    0 to 1: how likely the stretch is to be hard or impossible to pass.
``confidence``
    0 to 1: how sure whoever made the table is about ``risk``.
``assessed``
    When the risk was worked out, as an ISO 8601 time with a time zone
    (``2026-07-14T06:00:00+05:45``). Older rows count for less and stop
    counting after a while; see :class:`app.evidence.trust.TrustRules`.

It can come from a CSV or JSON file (:class:`FileRiskTable`) or from the
``road_stretch_risk`` database table (:class:`DatabaseRiskTable`), which
``scripts/load_stretch_risk.py`` fills from a file. There is no model code in
the app: whatever produced the numbers (a notebook, a GIS layer, the ML team's
batch job) stays outside it.
"""

from __future__ import annotations

import csv
import json
import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.models import RoadStretchRisk

COLUMNS = ("road_stretch_id", "risk", "confidence", "assessed")
MAX_ERRORS = 20


@dataclass(frozen=True)
class StretchRisk:
    road_stretch_id: str
    risk: float
    confidence: float
    assessed: datetime
    source: str | None = None


class RiskTableError(ValueError):
    """The file or rows are not a valid risk table. ``problems`` lists each one."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems[:MAX_ERRORS]))
        self.problems = problems


def _unit(value: Any, name: str) -> float:
    number = float(value)
    if math.isnan(number) or not 0.0 <= number <= 1.0:
        raise ValueError(f"{name} must be between 0 and 1")
    return number


def _when(value: Any) -> datetime:
    if isinstance(value, datetime):
        moment = value
    else:
        text = str(value).strip()
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if moment.tzinfo is None:
        raise ValueError("assessed needs a time zone, for example +05:45")
    return moment


def parse_rows(rows: Iterable[Mapping[str, Any]], source: str | None = None) -> list[StretchRisk]:
    """Check every row; raise :class:`RiskTableError` listing all problems at once."""
    problems: list[str] = []
    parsed: dict[str, StretchRisk] = {}
    for line, row in enumerate(rows, start=1):
        missing = [column for column in COLUMNS if row.get(column) in (None, "")]
        if missing:
            problems.append(f"row {line}: missing {', '.join(missing)}")
            continue
        stretch = str(row["road_stretch_id"]).strip()
        try:
            item = StretchRisk(
                road_stretch_id=stretch,
                risk=_unit(row["risk"], "risk"),
                confidence=_unit(row["confidence"], "confidence"),
                assessed=_when(row["assessed"]),
                source=source,
            )
        except (TypeError, ValueError) as exc:
            problems.append(f"row {line} ({stretch}): {exc}")
            continue
        if stretch in parsed:
            problems.append(f"row {line}: {stretch} appears more than once")
            continue
        parsed[stretch] = item
    if problems:
        raise RiskTableError(problems)
    return list(parsed.values())


def parse_file(path: str | Path) -> list[StretchRisk]:
    """Read a ``.csv`` (with a header row) or ``.json`` (a list of objects) file."""
    file = Path(path)
    suffix = file.suffix.lower()
    if suffix == ".csv":
        with file.open(newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            absent = [column for column in COLUMNS if column not in (reader.fieldnames or [])]
            if absent:
                raise RiskTableError([f"the header row is missing {', '.join(absent)}"])
            return parse_rows(list(reader), source=file.name)
    if suffix == ".json":
        data = json.loads(file.read_text(encoding="utf-8"))
        rows = data.get("rows") if isinstance(data, dict) else data
        if not isinstance(rows, list):
            raise RiskTableError(["expected a list of rows, or an object with a 'rows' list"])
        return parse_rows(rows, source=file.name)
    raise RiskTableError([f"use a .csv or .json file, not {suffix or 'no extension'}"])


class RiskTable(Protocol):
    """Where the evidence service reads ``road_stretch_risk`` from."""

    async def load(self) -> dict[str, StretchRisk]: ...


class EmptyRiskTable:
    async def load(self) -> dict[str, StretchRisk]:
        return {}


class StaticRiskTable:
    """Rows already in memory (tests and replay)."""

    def __init__(self, rows: Iterable[StretchRisk]) -> None:
        self._rows = {row.road_stretch_id: row for row in rows}

    async def load(self) -> dict[str, StretchRisk]:
        return dict(self._rows)


class FileRiskTable:
    """Reads a CSV or JSON file, again only when the file changes."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._stamp: tuple[float, int] | None = None
        self._rows: dict[str, StretchRisk] = {}

    async def load(self) -> dict[str, StretchRisk]:
        stat = self.path.stat()
        stamp = (stat.st_mtime, stat.st_size)
        if stamp != self._stamp:
            self._rows = {row.road_stretch_id: row for row in parse_file(self.path)}
            self._stamp = stamp
        return dict(self._rows)


class DatabaseRiskTable:
    """Reads the ``road_stretch_risk`` table."""

    def __init__(self, factory: async_sessionmaker[AsyncSession]) -> None:
        self._factory = factory

    async def load(self) -> dict[str, StretchRisk]:
        async with self._factory() as db:
            rows = (await db.execute(select(RoadStretchRisk))).scalars().all()
        return {
            row.road_stretch_id: StretchRisk(
                row.road_stretch_id, row.risk, row.confidence, row.assessed, row.source
            )
            for row in rows
        }


async def replace_table(db: AsyncSession, rows: Iterable[StretchRisk]) -> int:
    """Replace the whole ``road_stretch_risk`` table in one transaction."""
    items = list(rows)
    await db.execute(delete(RoadStretchRisk))
    db.add_all(
        RoadStretchRisk(
            road_stretch_id=item.road_stretch_id,
            risk=item.risk,
            confidence=item.confidence,
            assessed=item.assessed,
            source=item.source,
        )
        for item in items
    )
    await db.commit()
    return len(items)
