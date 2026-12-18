"""The road evidence service: stores evidence, applies the trust rules, feeds routing.

* Trust is decided here, from the login, never from the request body: a
  signed-in account's report is ``SIGNED_IN``, no login is ``ANONYMOUS``, a
  photo result is ``MODEL``. Only the official road update screen makes
  ``OFFICIAL`` evidence, and this service reads those closures straight from
  the road update store; nothing a client sends here can become official.
* Every verdict that changes is stored in ``road_assessments`` with its
  reasons and the evidence it used.
* :meth:`RoadEvidenceService.effects` turns verdicts into routing effects:
  ``IMPASSABLE`` blocks the stretch and ``CAUTION`` slows it, both at citizen
  priority, so any official update on the same stretch still wins.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.enums import RoadCondition, RoadUpdateDirection
from app.domain.models import RoadAssessment, RoadEvidenceRow
from app.evidence.photo import condition_from_prediction
from app.evidence.risk_table import EmptyRiskTable, RiskTable, StretchRisk
from app.evidence.trust import (
    ANONYMOUS_SOURCE,
    DEFAULT_RULES,
    MAP_ONLY,
    Assessment,
    Evidence,
    EvidenceKind,
    Reason,
    RoadStatus,
    Trust,
    TrustRules,
    assess,
    assess_all,
)
from app.infrastructure.config import settings
from app.routing.conditions import ALL_VEHICLES, ConditionSource, StretchEffect
from app.security.rbac import Principal

OfficialSource = Callable[[], Awaitable[Sequence[StretchEffect]]]


def trust_for(principal: Principal | None) -> tuple[Trust, str]:
    """``(trust, source key)`` for a report. Never ``OFFICIAL``, whoever sends it."""
    if principal is None:
        return Trust.ANONYMOUS, ANONYMOUS_SOURCE
    return Trust.SIGNED_IN, f"user:{principal.user_id}"


def official_closures(effects: Iterable[StretchEffect]) -> list[Evidence]:
    """Official full closures (both directions, all vehicles) as evidence."""
    return [
        Evidence(
            id=f"official:{effect.update_id}:{effect.stretch_id}",
            stretch_id=effect.stretch_id,
            kind=EvidenceKind.OFFICIAL_CLOSURE,
            trust=Trust.OFFICIAL,
            condition=RoadCondition.IMPASSABLE,
            observed_at=effect.starts_at,
            source_key=f"official:{effect.update_id}",
            valid_until=effect.ends_at,
            detail={"update_id": effect.update_id, "cause": effect.cause},
        )
        for effect in effects
        if effect.source is ConditionSource.OFFICIAL
        and effect.kind == "CLOSED"
        and effect.direction is RoadUpdateDirection.BOTH
        and effect.blocked == ALL_VEHICLES
    ]


def effects_from_assessments(assessments: Iterable[Assessment]) -> list[StretchEffect]:
    """Routing effects for crowd verdicts. ``CLOSED`` comes from road updates already."""
    result: list[StretchEffect] = []
    for item in assessments:
        if item.status is RoadStatus.IMPASSABLE:
            result.append(
                StretchEffect(
                    stretch_id=item.stretch_id,
                    direction=RoadUpdateDirection.BOTH,
                    starts_at=item.assessed_at,
                    ends_at=item.valid_until,
                    blocked=ALL_VEHICLES,
                    source=ConditionSource.CITIZEN_REPORT,
                    kind="CLOSED",
                    cause="REPORTED_BLOCKED",
                    update_id=f"evidence:{item.stretch_id}",
                    updated_at=item.assessed_at,
                    blocks_overlaps=True,
                )
            )
        elif (
            item.status is RoadStatus.CAUTION
            and item.condition is not None
            and all(reason.code != MAP_ONLY for reason in item.reasons)
        ):
            full = settings.routing_condition_multipliers.get(item.condition.value, 2.0)
            full = min(full, settings.routing_condition_multipliers["DANGEROUS"])
            factor = 1.0 + (full - 1.0) * item.confidence
            if factor > 1.01:
                result.append(
                    StretchEffect(
                        stretch_id=item.stretch_id,
                        direction=RoadUpdateDirection.BOTH,
                        starts_at=item.assessed_at,
                        ends_at=item.valid_until,
                        blocked=frozenset(),
                        source=ConditionSource.CITIZEN_REPORT,
                        time_factor=round(factor, 2),
                        kind="SLOW",
                        cause="REPORTED_TROUBLE",
                        update_id=f"evidence:{item.stretch_id}",
                        updated_at=item.assessed_at,
                    )
                )
    return result


# ---------------------------------------------------------------------- storage


class EvidenceRepository(Protocol):
    async def add(self, item: Evidence, created_by: uuid.UUID | None) -> None: ...

    async def since(self, moment: datetime) -> list[Evidence]: ...

    async def latest(self, stretch_ids: Iterable[str]) -> dict[str, Assessment]: ...

    async def save(self, assessment: Assessment) -> None: ...

    async def history(self, stretch_id: str, limit: int = 50) -> list[dict[str, Any]]: ...


def _assessment_dict(item: Assessment) -> dict[str, Any]:
    return {
        "stretch_id": item.stretch_id,
        "status": item.status.value,
        "confidence": item.confidence,
        "reasons": [reason.as_dict() for reason in item.reasons],
        "evidence_ids": list(item.evidence_ids),
        "assessed_at": item.assessed_at.isoformat(),
    }


class MemoryEvidenceRepository:
    """In-process storage for tests and the demo map."""

    def __init__(self) -> None:
        self.evidence: list[Evidence] = []
        self.assessments: list[Assessment] = []

    async def add(self, item: Evidence, created_by: uuid.UUID | None) -> None:
        self.evidence.append(item)

    async def since(self, moment: datetime) -> list[Evidence]:
        return [item for item in self.evidence if item.observed_at >= moment]

    async def latest(self, stretch_ids: Iterable[str]) -> dict[str, Assessment]:
        wanted = set(stretch_ids)
        found: dict[str, Assessment] = {}
        for item in self.assessments:
            if item.stretch_id in wanted:
                found[item.stretch_id] = item
        return found

    async def save(self, assessment: Assessment) -> None:
        self.assessments.append(assessment)

    async def history(self, stretch_id: str, limit: int = 50) -> list[dict[str, Any]]:
        rows = [item for item in self.assessments if item.stretch_id == stretch_id]
        return [_assessment_dict(item) for item in reversed(rows[-limit:])]


class DatabaseEvidenceRepository:
    def __init__(self, factory: async_sessionmaker[AsyncSession]) -> None:
        self._factory = factory

    async def add(self, item: Evidence, created_by: uuid.UUID | None) -> None:
        async with self._factory() as db:
            db.add(
                RoadEvidenceRow(
                    id=uuid.UUID(item.id),
                    stretch_id=item.stretch_id,
                    kind=item.kind.value,
                    trust=item.trust.value,
                    condition=item.condition.value,
                    confidence=item.confidence,
                    source_key=item.source_key,
                    observed_at=item.observed_at,
                    valid_until=item.valid_until,
                    created_by=created_by,
                    detail=dict(item.detail),
                )
            )
            await db.commit()

    async def since(self, moment: datetime) -> list[Evidence]:
        async with self._factory() as db:
            rows = (
                (
                    await db.execute(
                        select(RoadEvidenceRow).where(RoadEvidenceRow.observed_at >= moment)
                    )
                )
                .scalars()
                .all()
            )
        return [
            Evidence(
                id=str(row.id),
                stretch_id=row.stretch_id,
                kind=EvidenceKind(row.kind),
                trust=Trust(row.trust),
                condition=RoadCondition(row.condition),
                observed_at=row.observed_at,
                source_key=row.source_key,
                confidence=row.confidence,
                valid_until=row.valid_until,
                detail=row.detail or {},
            )
            for row in rows
        ]

    async def latest(self, stretch_ids: Iterable[str]) -> dict[str, Assessment]:
        wanted = list(set(stretch_ids))
        if not wanted:
            return {}
        async with self._factory() as db:
            rows = (
                (
                    await db.execute(
                        select(RoadAssessment)
                        .where(RoadAssessment.stretch_id.in_(wanted))
                        .order_by(
                            RoadAssessment.stretch_id,
                            RoadAssessment.assessed_at.desc(),
                            RoadAssessment.id.desc(),
                        )
                        .distinct(RoadAssessment.stretch_id)
                    )
                )
                .scalars()
                .all()
            )
        return {
            row.stretch_id: Assessment(
                stretch_id=row.stretch_id,
                status=RoadStatus(row.status),
                confidence=row.confidence,
                reasons=tuple(
                    Reason(r["code"], r["message"], tuple(r.get("evidence_ids", ())))
                    for r in row.reasons
                ),
                evidence_ids=tuple(row.evidence_ids),
                assessed_at=row.assessed_at,
            )
            for row in rows
        }

    async def save(self, assessment: Assessment) -> None:
        async with self._factory() as db:
            db.add(
                RoadAssessment(
                    stretch_id=assessment.stretch_id,
                    status=assessment.status.value,
                    confidence=assessment.confidence,
                    reasons=[reason.as_dict() for reason in assessment.reasons],
                    evidence_ids=list(assessment.evidence_ids),
                    assessed_at=assessment.assessed_at,
                )
            )
            await db.commit()

    async def history(self, stretch_id: str, limit: int = 50) -> list[dict[str, Any]]:
        async with self._factory() as db:
            rows = (
                (
                    await db.execute(
                        select(RoadAssessment)
                        .where(RoadAssessment.stretch_id == stretch_id)
                        .order_by(RoadAssessment.assessed_at.desc(), RoadAssessment.id.desc())
                        .limit(limit)
                    )
                )
                .scalars()
                .all()
            )
        return [
            {
                "stretch_id": row.stretch_id,
                "status": row.status,
                "confidence": row.confidence,
                "reasons": row.reasons,
                "evidence_ids": row.evidence_ids,
                "assessed_at": row.assessed_at.isoformat(),
            }
            for row in rows
        ]


# ---------------------------------------------------------------------- service


class RoadEvidenceService:
    def __init__(
        self,
        repository: EvidenceRepository,
        *,
        risk_table: RiskTable | None = None,
        officials: OfficialSource | None = None,
        rules: TrustRules = DEFAULT_RULES,
        cache_seconds: float | None = None,
    ) -> None:
        self.repository = repository
        self.risk_table = risk_table or EmptyRiskTable()
        self._officials = officials
        self.rules = rules
        self.cache_seconds = (
            settings.road_evidence_refresh_seconds if cache_seconds is None else cache_seconds
        )
        self._cache: dict[str, Assessment] = {}
        self._cached_at: datetime | None = None
        #: Bumped whenever a verdict changes, so routing knows to rebuild.
        self.version = 0

    @classmethod
    def for_database(
        cls, factory: async_sessionmaker[AsyncSession] | None = None
    ) -> RoadEvidenceService:
        from app.evidence.risk_table import DatabaseRiskTable, FileRiskTable
        from app.infrastructure.database import get_session_factory

        factory = factory or get_session_factory()
        risk: RiskTable
        if settings.stretch_risk_file:
            risk = FileRiskTable(settings.stretch_risk_file)
        else:
            risk = DatabaseRiskTable(factory)
        return cls(DatabaseEvidenceRepository(factory), risk_table=risk)

    def set_official_source(self, officials: OfficialSource | None) -> None:
        self._officials = officials

    # ------------------------------------------------------------------ inputs

    async def submit_report(
        self,
        *,
        principal: Principal | None,
        stretch_id: str,
        condition: RoadCondition,
        notes: str | None = None,
        media_reference: str | None = None,
        now: datetime | None = None,
    ) -> tuple[Evidence, Assessment]:
        """A person's report. Its trust comes from the login, never from the body."""
        now = now or datetime.now(tz=UTC)
        trust, source_key = trust_for(principal)
        item = Evidence(
            id=str(uuid.uuid4()),
            stretch_id=stretch_id,
            kind=EvidenceKind.CITIZEN_REPORT,
            trust=trust,
            condition=condition,
            observed_at=now,
            source_key=source_key,
            detail={
                key: value
                for key, value in {"notes": notes, "media_reference": media_reference}.items()
                if value
            },
        )
        await self.repository.add(item, principal.user_id if principal else None)
        return item, await self.reassess(stretch_id, now)

    async def submit_photo_result(
        self,
        *,
        stretch_id: str,
        prediction: Mapping[str, Any],
        uploader: Principal | None,
        media_hash: str | None = None,
        now: datetime | None = None,
    ) -> tuple[Evidence | None, Assessment]:
        """A photo-model result (contract 1.0.0). For the report pipeline to call.

        The photo counts as coming from whoever uploaded it, so a person's photo
        and their own report are one source, not two.
        """
        now = now or datetime.now(tz=UTC)
        found = condition_from_prediction(prediction)
        if found is None:
            return None, await self.reassess(stretch_id, now)
        condition, confidence = found
        _, source_key = trust_for(uploader)
        item = Evidence(
            id=str(uuid.uuid4()),
            stretch_id=stretch_id,
            kind=EvidenceKind.PHOTO_MODEL,
            trust=Trust.MODEL,
            condition=condition,
            observed_at=now,
            source_key=source_key,
            confidence=confidence,
            detail={"model_version": prediction.get("model_version"), "media_hash": media_hash},
        )
        await self.repository.add(item, uploader.user_id if uploader else None)
        return item, await self.reassess(stretch_id, now)

    # ------------------------------------------------------------------ verdicts

    async def _evidence(self, now: datetime) -> list[Evidence]:
        items = await self.repository.since(self.rules.oldest_relevant(now))
        if self._officials is not None:
            items += official_closures(await self._officials())
        return items

    async def _risks(self) -> dict[str, StretchRisk]:
        return await self.risk_table.load()

    async def _store_changes(self, verdicts: Mapping[str, Assessment]) -> None:
        previous = await self.repository.latest(verdicts)
        changed = False
        for stretch_id, verdict in verdicts.items():
            before = previous.get(stretch_id)
            if before is None and verdict.status is RoadStatus.UNKNOWN:
                continue
            if not verdict.same_verdict(before):
                await self.repository.save(verdict)
                changed = True
        if changed:
            self.version += 1

    async def reassess(self, stretch_id: str, now: datetime | None = None) -> Assessment:
        now = now or datetime.now(tz=UTC)
        evidence = [item for item in await self._evidence(now) if item.stretch_id == stretch_id]
        verdict = assess(
            stretch_id, evidence, now, risk=(await self._risks()).get(stretch_id), rules=self.rules
        )
        await self._store_changes({stretch_id: verdict})
        self._cache[stretch_id] = verdict
        self._cached_at = None  # the full picture changed; rebuild on next read
        return verdict

    async def current(
        self, now: datetime | None = None, *, force: bool = False
    ) -> dict[str, Assessment]:
        """Verdict for every stretch with current evidence (cached briefly)."""
        now = now or datetime.now(tz=UTC)
        fresh = (
            self._cached_at is not None
            and (now - self._cached_at).total_seconds() < self.cache_seconds
        )
        if fresh and not force:
            return dict(self._cache)
        verdicts = assess_all(
            await self._evidence(now),
            now,
            risks=await self._risks(),
            rules=self.rules,
            stretches=self._cache,  # so a stretch whose evidence aged out goes back to UNKNOWN
        )
        await self._store_changes(verdicts)
        self._cache = {sid: v for sid, v in verdicts.items() if v.status is not RoadStatus.UNKNOWN}
        self._cached_at = now
        return dict(self._cache)

    async def effects(self, now: datetime | None = None) -> list[StretchEffect]:
        return effects_from_assessments((await self.current(now)).values())

    async def history(self, stretch_id: str, limit: int = 50) -> list[dict[str, Any]]:
        return await self.repository.history(stretch_id, limit)
