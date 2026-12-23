"""Keeps road evidence, runs the rules, and hands routing the result.

Two storage choices behind one interface: memory (tests, demo mode) and the
database (the real app). The rules in ``rules.py`` are the same for both.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from sqlalchemy import select

from app.domain.enums import RoadCondition, RoadUpdateDirection, Vehicle
from app.roadevidence.models import RoadAssessmentRow, RoadClearance, RoadEvidenceItem
from app.roadevidence.rain import NoRainSource, RainSource
from app.roadevidence.risk_table import NoRiskSource, RiskSource
from app.roadevidence.rules import (
    DEFAULT_PARAMS,
    Assessment,
    Clearance,
    OfficialFact,
    Params,
    Reason,
    Report,
    Source,
    Status,
    assess,
    rain_scale,
)
from app.routing.conditions import ConditionSource, StretchEffect

logger = logging.getLogger(__name__)

CITIZEN_REPORT = "CITIZEN_REPORT"
PHOTO_MODEL = "PHOTO_MODEL"

#: Shown with a reported slowdown. ``CAUSE_TEXT`` in ``routing/network.py`` words it.
REPORTED_CAUSE = "CITIZEN_REPORTS"

Listener = Callable[[], Awaitable[None]]
OfficialEffects = Callable[[], list[StretchEffect]]


@dataclass(frozen=True)
class StoredItem:
    id: str
    stretch_id: str
    kind: str
    condition: RoadCondition
    observed_at: datetime
    reporter: str | None = None
    confidence: float | None = None
    media_reference: str | None = None
    notes: str | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    #: Keyed hashes of the network address and device id; never the raw values.
    source_key: str | None = None
    device_key: str | None = None
    #: When the reporter's account was created, to tell new accounts from old ones.
    reporter_since: datetime | None = None
    #: The citizen observation this report came from, if any.
    observation_id: str | None = None

    def as_report(self) -> Report:
        if self.kind == PHOTO_MODEL:
            return Report(
                self.id,
                Source.PHOTO_MODEL,
                self.condition,
                self.observed_at,
                confidence=self.confidence,
            )
        source = Source.CITIZEN if self.reporter else Source.ANONYMOUS
        return Report(
            self.id,
            source,
            self.condition,
            self.observed_at,
            reporter=self.reporter,
            source_key=self.source_key,
            device_key=self.device_key,
            account_age=None
            if self.reporter_since is None
            else self.observed_at - self.reporter_since,
        )


class EvidenceRepository(Protocol):
    async def add_item(self, item: StoredItem) -> None: ...
    async def items_since(self, stretch_id: str, since: datetime) -> list[StoredItem]: ...
    async def items_by_reporter(self, reporter: str, limit: int) -> list[StoredItem]: ...
    async def stretches_since(self, since: datetime) -> list[str]: ...
    async def add_assessment(self, assessment: Assessment) -> None: ...
    async def latest_assessment(self, stretch_id: str) -> Assessment | None: ...
    async def assessments(self, stretch_id: str, limit: int) -> list[Assessment]: ...


class InMemoryRepository:
    def __init__(self) -> None:
        self.items: list[StoredItem] = []
        self.history: list[Assessment] = []

    async def add_item(self, item: StoredItem) -> None:
        self.items.append(item)

    async def items_since(self, stretch_id: str, since: datetime) -> list[StoredItem]:
        return [i for i in self.items if i.stretch_id == stretch_id and i.observed_at >= since]

    async def items_by_reporter(self, reporter: str, limit: int) -> list[StoredItem]:
        mine = [i for i in self.items if i.reporter == reporter]
        return sorted(mine, key=lambda i: i.observed_at, reverse=True)[:limit]

    async def stretches_since(self, since: datetime) -> list[str]:
        return sorted({i.stretch_id for i in self.items if i.observed_at >= since})

    async def add_assessment(self, assessment: Assessment) -> None:
        self.history.append(assessment)

    async def latest_assessment(self, stretch_id: str) -> Assessment | None:
        found = [a for a in self.history if a.stretch_id == stretch_id]
        return found[-1] if found else None

    async def assessments(self, stretch_id: str, limit: int) -> list[Assessment]:
        found = [a for a in self.history if a.stretch_id == stretch_id]
        return list(reversed(found))[:limit]


def _assessment_from_row(row: RoadAssessmentRow) -> Assessment:
    reasons = [
        Reason(
            code=r["code"],
            text=r["text"],
            source=Source(r["source"]),
            weight=r.get("weight") or 0.0,
            ref=r.get("ref"),
            age_minutes=r.get("age_minutes"),
        )
        for r in row.reasons
    ]
    return Assessment(
        row.road_stretch_id,
        Status(row.status),
        row.confidence,
        reasons,
        row.computed_at,
        row.inputs,
    )


class ClearanceSource(Protocol):
    async def active(self, stretch_id: str, now: datetime) -> Clearance | None: ...


class NoClearances:
    async def active(self, stretch_id: str, now: datetime) -> Clearance | None:
        return None


class SqlClearances:
    """Staff checks that a road is clear, from ``road_clearances``."""

    def __init__(self, session_factory: Callable[[], Any]) -> None:
        self.session_factory = session_factory

    async def active(self, stretch_id: str, now: datetime) -> Clearance | None:
        async with self.session_factory() as db:
            row = (
                await db.execute(
                    select(RoadClearance)
                    .where(
                        RoadClearance.road_stretch_id == stretch_id,
                        RoadClearance.ended_at.is_(None),
                        RoadClearance.checked_at <= now,
                        RoadClearance.expires_at > now,
                    )
                    .order_by(RoadClearance.checked_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
        if row is None:
            return None
        return Clearance(str(row.id), row.checked_at, row.expires_at, row.reason)


class SqlRepository:
    def __init__(self, session_factory: Callable[[], Any]) -> None:
        self.session_factory = session_factory

    async def add_item(self, item: StoredItem) -> None:
        async with self.session_factory() as db:
            db.add(
                RoadEvidenceItem(
                    id=uuid.UUID(item.id),
                    road_stretch_id=item.stretch_id,
                    kind=item.kind,
                    condition=item.condition.value,
                    reporter_user_id=uuid.UUID(item.reporter) if item.reporter else None,
                    confidence=item.confidence,
                    observed_at=item.observed_at,
                    media_reference=item.media_reference,
                    notes=item.notes,
                    source_hash=item.source_key,
                    device_hash=item.device_key,
                    reporter_since=item.reporter_since,
                    observation_id=uuid.UUID(item.observation_id) if item.observation_id else None,
                )
            )
            await db.commit()

    async def items_since(self, stretch_id: str, since: datetime) -> list[StoredItem]:
        return await self._select(
            select(RoadEvidenceItem).where(
                RoadEvidenceItem.road_stretch_id == stretch_id,
                RoadEvidenceItem.observed_at >= since,
            )
        )

    async def items_by_reporter(self, reporter: str, limit: int) -> list[StoredItem]:
        return await self._select(
            select(RoadEvidenceItem)
            .where(RoadEvidenceItem.reporter_user_id == uuid.UUID(reporter))
            .order_by(RoadEvidenceItem.observed_at.desc())
            .limit(limit)
        )

    async def _select(self, query: Any) -> list[StoredItem]:
        async with self.session_factory() as db:
            rows = (await db.execute(query)).scalars().all()
        return [
            StoredItem(
                id=str(r.id),
                stretch_id=r.road_stretch_id,
                kind=r.kind,
                condition=RoadCondition(r.condition),
                observed_at=r.observed_at,
                reporter=str(r.reporter_user_id) if r.reporter_user_id else None,
                confidence=r.confidence,
                media_reference=r.media_reference,
                notes=r.notes,
                created_at=r.created_at,
                source_key=r.source_hash,
                device_key=r.device_hash,
                reporter_since=r.reporter_since,
                observation_id=str(r.observation_id) if r.observation_id else None,
            )
            for r in rows
        ]

    async def stretches_since(self, since: datetime) -> list[str]:
        async with self.session_factory() as db:
            rows = await db.execute(
                select(RoadEvidenceItem.road_stretch_id)
                .where(RoadEvidenceItem.observed_at >= since)
                .distinct()
            )
            return sorted(rows.scalars().all())

    async def add_assessment(self, assessment: Assessment) -> None:
        async with self.session_factory() as db:
            db.add(
                RoadAssessmentRow(
                    id=uuid.uuid4(),
                    road_stretch_id=assessment.stretch_id,
                    status=assessment.status.value,
                    confidence=min(1.0, max(0.0, assessment.confidence)),
                    reasons=assessment.reasons_as_dicts(),
                    inputs=assessment.inputs,
                    computed_at=assessment.computed_at,
                )
            )
            await db.commit()

    async def latest_assessment(self, stretch_id: str) -> Assessment | None:
        found = await self.assessments(stretch_id, 1)
        return found[0] if found else None

    async def assessments(self, stretch_id: str, limit: int) -> list[Assessment]:
        async with self.session_factory() as db:
            rows = (
                (
                    await db.execute(
                        select(RoadAssessmentRow)
                        .where(RoadAssessmentRow.road_stretch_id == stretch_id)
                        .order_by(RoadAssessmentRow.computed_at.desc())
                        .limit(limit)
                    )
                )
                .scalars()
                .all()
            )
        return [_assessment_from_row(r) for r in rows]


def _same(a: Assessment | None, b: Assessment) -> bool:
    """Is ``b`` no news compared with ``a``? Avoids storing the same conclusion every refresh."""
    return (
        a is not None
        and a.status is b.status
        and abs(a.confidence - b.confidence) < 0.02
        and {r.code for r in a.reasons} == {r.code for r in b.reasons}
    )


class RoadEvidenceBoard:
    """Submit evidence, assess stretches, and give routing its effects."""

    def __init__(
        self,
        repository: EvidenceRepository | None = None,
        *,
        risk: RiskSource | None = None,
        rain: RainSource | None = None,
        officials: OfficialEffects | None = None,
        clearances: ClearanceSource | None = None,
        rules: Callable[[], Awaitable[Params]] | None = None,
        params: Params = DEFAULT_PARAMS,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        refresh_seconds: float = 30.0,
    ) -> None:
        self.repository: EvidenceRepository = repository or InMemoryRepository()
        self.risk: RiskSource = risk or NoRiskSource()
        #: Accumulated rain per stretch. With none, the risk table has no effect.
        self.rain: RainSource = rain or NoRainSource()
        self.officials = officials
        #: Staff checks that a road is clear. With none, nothing is cleared.
        self.clearances: ClearanceSource = clearances or NoClearances()
        #: The stored rule values (an administrator may change some); read on refresh.
        self.rules = rules
        self.params = params
        self.clock = clock
        self.refresh_seconds = refresh_seconds
        self.version = 0
        self._effects: list[StretchEffect] = []
        self._signature: tuple[tuple[str, str], ...] = ()
        self._loaded_at = -1e9
        self._listeners: list[Listener] = []
        self._lock = asyncio.Lock()

    def subscribe(self, listener: Listener) -> None:
        self._listeners.append(listener)

    # ------------------------------------------------------------------ writing

    async def submit_citizen(
        self,
        stretch_id: str,
        condition: RoadCondition,
        *,
        reporter: str | None,
        notes: str | None = None,
        media_reference: str | None = None,
        source_key: str | None = None,
        device_key: str | None = None,
        reporter_since: datetime | None = None,
        observation_id: str | None = None,
    ) -> StoredItem:
        """Store a citizen report. ``reporter`` is the signed-in user id, or None if anonymous.

        The caller never chooses weight, source or confidence: the server does.
        ``source_key`` and ``device_key`` are keyed hashes (see ``reporting.py``) used
        to count one address or device once; ``reporter_since`` is the account's age.
        """
        item = StoredItem(
            id=str(uuid.uuid4()),
            stretch_id=stretch_id,
            kind=CITIZEN_REPORT,
            condition=condition,
            observed_at=self.clock(),
            reporter=reporter,
            notes=notes,
            media_reference=media_reference,
            source_key=source_key,
            device_key=device_key,
            reporter_since=reporter_since if reporter else None,
            observation_id=observation_id,
        )
        await self.repository.add_item(item)
        await self.assess(stretch_id)
        await self._changed()
        return item

    async def submit_photo_result(
        self,
        stretch_id: str,
        condition: RoadCondition,
        confidence: float,
        *,
        observed_at: datetime | None = None,
        media_reference: str | None = None,
    ) -> StoredItem:
        """Store a photo-model result. For the server's own pipeline; there is no public route."""
        item = StoredItem(
            id=str(uuid.uuid4()),
            stretch_id=stretch_id,
            kind=PHOTO_MODEL,
            condition=condition,
            observed_at=observed_at or self.clock(),
            confidence=min(1.0, max(0.0, confidence)),
            media_reference=media_reference,
        )
        await self.repository.add_item(item)
        await self.assess(stretch_id)
        await self._changed()
        return item

    # ------------------------------------------------------------------ reading

    def official_facts(self, stretch_id: str, now: datetime) -> list[OfficialFact]:
        return self._official_facts(stretch_id, now)

    def _official_facts(self, stretch_id: str, now: datetime) -> list[OfficialFact]:
        facts: list[OfficialFact] = []
        for effect in self.officials() if self.officials else []:
            if effect.stretch_id != stretch_id or effect.starts_at > now:
                continue
            if effect.ends_at is not None and effect.ends_at <= now:
                continue
            facts.append(
                OfficialFact(effect.update_id, bool(effect.blocked), effect.kind, effect.cause)
            )
        return facts

    async def assess(self, stretch_id: str, *, store: bool = True) -> Assessment:
        now = self.clock()
        items = await self.repository.items_since(stretch_id, now - self.params.max_age)
        result = assess(
            stretch_id,
            now,
            official=self._official_facts(stretch_id, now),
            reports=[item.as_report() for item in items],
            risk=await self.risk.latest(stretch_id),
            rain=await self.rain.totals(stretch_id, now, self.params),
            params=self.params,
            cleared=await self.clearances.active(stretch_id, now),
        )
        if store and not _same(await self.repository.latest_assessment(stretch_id), result):
            await self.repository.add_assessment(result)
        return result

    async def changed(self) -> None:
        """Something outside the board (a staff check) changed what it decides."""
        await self._changed()

    async def history(self, stretch_id: str, limit: int = 20) -> list[Assessment]:
        return await self.repository.assessments(stretch_id, limit)

    # ------------------------------------------------------------------ routing

    async def ensure_fresh(self) -> None:
        if time.monotonic() - self._loaded_at < self.refresh_seconds:
            return
        async with self._lock:
            if time.monotonic() - self._loaded_at < self.refresh_seconds:
                return
            await self.refresh()

    async def refresh(self) -> None:
        """Re-assess every stretch with recent evidence; routing sees the result."""
        if self.rules is not None:
            try:
                self.params = await self.rules()
            except Exception:
                logger.exception("Could not read the stored rules; keeping the current ones")
        now = self.clock()
        effects: list[StretchEffect] = []
        stretches = set(await self.repository.stretches_since(now - self.params.max_age))
        # Where it has rained, the risk table may matter even with no reports.
        stretches.update(await self.rain.wet_stretches(now, self.params))
        candidates = getattr(self.risk, "candidates", None)
        if candidates is not None:
            for stretch_id in await candidates(self.params):
                if stretch_id not in stretches and rain_scale(
                    await self.rain.totals(stretch_id, now, self.params), self.params
                ):
                    stretches.add(stretch_id)
        for stretch_id in sorted(stretches):
            result = await self.assess(stretch_id)
            effect = effect_for(result, now, self.params)
            if effect is not None:
                effects.append(effect)
        signature = tuple(sorted((e.stretch_id, e.kind + str(e.time_factor)) for e in effects))
        self._loaded_at = time.monotonic()
        if signature != self._signature:
            self._effects, self._signature = effects, signature
            self.version += 1
            await self._changed()

    def effects(self) -> list[StretchEffect]:
        return list(self._effects)

    async def _changed(self) -> None:
        self._loaded_at = -1e9  # recompute routing effects on the next read
        for listener in list(self._listeners):
            try:
                await listener()
            except Exception:
                logger.exception("Road evidence listener failed")


def effect_for(
    result: Assessment, now: datetime, params: Params = DEFAULT_PARAMS
) -> StretchEffect | None:
    """Routing effect of a reported (non-official) assessment. Official ones already exist.

    A reported verdict only ever slows a stretch, by at most
    ``params.max_reported_time_factor``. It never blocks it: removing a road from
    the routing graph is for an official closure alone.
    """
    if result.inputs.get("official"):
        return None
    if result.status is Status.LIKELY_BLOCKED:
        factor = params.likely_blocked_time_factor
    elif result.status is Status.CAUTION:
        factor = params.caution_time_factor
    else:
        return None
    factor = max(1.0, min(factor, params.max_reported_time_factor))
    return StretchEffect(
        stretch_id=result.stretch_id,
        direction=RoadUpdateDirection.BOTH,
        starts_at=now - timedelta(seconds=1),
        ends_at=None,
        blocked=frozenset[Vehicle](),
        source=ConditionSource.CITIZEN_REPORT,
        time_factor=factor,
        kind="SLOW",
        cause=REPORTED_CAUSE,
        updated_at=result.computed_at,
    )
