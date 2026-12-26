"""Official road updates: stored in PostGIS, cached in memory, turned into effects.

An update is never deleted. Editing, ending early and extending each change the
row and append a :class:`~app.domain.models.RoadUpdateEvent` with the row as it
was before and after, so the full history can always be shown. The database
itself refuses DELETE on both tables and UPDATE on the history.

Status is never stored. It comes from the times:

* PLANNED: ``starts_at`` is in the future,
* ACTIVE: started and not yet ended,
* ENDED: ended early (``ended_at``) or past ``expected_end_at``.

So a closure expires on time with nobody touching it, including after a
restart, because the times are in the database and the cache reloads them.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.core_models import Municipality, User
from app.domain.enums import (
    RoadUpdateAction,
    RoadUpdateCause,
    RoadUpdateDirection,
    RoadUpdateKind,
    RoadUpdateStatus,
    UserRole,
    Vehicle,
)
from app.domain.models import RoadUpdate, RoadUpdateEvent
from app.infrastructure.config import settings
from app.routing.conditions import ALL_VEHICLES, ConditionSource, StretchEffect
from app.routing.network import RoadNetwork
from app.security.rbac import Principal

logger = logging.getLogger(__name__)

MAX_SEGMENTS = 300
#: Pedestrians may still walk both ways on a road made one-way for traffic.
ONE_WAY_BLOCKS = frozenset({Vehicle.CAR, Vehicle.MOTORCYCLE})
OPPOSITE = {
    RoadUpdateDirection.FORWARD: RoadUpdateDirection.BACKWARD,
    RoadUpdateDirection.BACKWARD: RoadUpdateDirection.FORWARD,
}


class RoadUpdateError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code


@dataclass(frozen=True)
class Segment:
    stretch_id: str
    direction: RoadUpdateDirection
    #: Only this part of the stretch, in metres from its first point. Both ``None``: all of it.
    from_m: float | None = None
    to_m: float | None = None

    @property
    def span(self) -> tuple[float, float] | None:
        if self.from_m is None or self.to_m is None:
            return None
        return (self.from_m, self.to_m)

    def as_json(self) -> dict[str, Any]:
        item: dict[str, Any] = {"stretch_id": self.stretch_id, "direction": self.direction.value}
        if self.span is not None:
            item["from_m"] = round(self.span[0], 2)
            item["to_m"] = round(self.span[1], 2)
        return item


@dataclass(frozen=True)
class OfficialUpdate:
    """Plain, immutable copy of a ``road_updates`` row used by routing."""

    id: uuid.UUID
    municipality_id: uuid.UUID
    kind: RoadUpdateKind
    cause: RoadUpdateCause
    segments: tuple[Segment, ...]
    allowed_vehicles: frozenset[Vehicle]
    slowdown_factor: float | None
    starts_at: datetime
    expected_end_at: datetime | None
    ended_at: datetime | None
    note: str | None
    road_names: tuple[str, ...]
    geometry: dict[str, Any]
    created_by: uuid.UUID
    updated_by: uuid.UUID
    created_at: datetime
    updated_at: datetime
    version: int
    import_version: str | None = None

    @property
    def effective_end(self) -> datetime | None:
        ends = [t for t in (self.expected_end_at, self.ended_at) if t is not None]
        return min(ends) if ends else None

    def status(self, now: datetime | None = None) -> RoadUpdateStatus:
        now = now or datetime.now(tz=UTC)
        end = self.effective_end
        if end is not None and end <= now:
            return RoadUpdateStatus.ENDED
        if self.starts_at > now:
            return RoadUpdateStatus.PLANNED
        return RoadUpdateStatus.ACTIVE

    def effects(self) -> list[StretchEffect]:
        """What this update means for routing, one effect per stretch."""
        name = ", ".join(self.road_names) or None
        result: list[StretchEffect] = []
        for segment in self.segments:
            direction = segment.direction
            blocked: frozenset[Vehicle] = ALL_VEHICLES
            factor = 1.0
            if self.kind == RoadUpdateKind.VEHICLE_RESTRICTION:
                blocked = ALL_VEHICLES - self.allowed_vehicles
            elif self.kind == RoadUpdateKind.ONE_WAY:
                # The selected direction stays open; the other is closed to traffic.
                direction = OPPOSITE.get(segment.direction, segment.direction)
                blocked = ONE_WAY_BLOCKS
            elif self.kind == RoadUpdateKind.SLOW:
                blocked = frozenset()
                factor = self.slowdown_factor or 2.0
            result.append(
                StretchEffect(
                    stretch_id=segment.stretch_id,
                    direction=direction,
                    starts_at=self.starts_at,
                    ends_at=self.effective_end,
                    blocked=blocked,
                    source=ConditionSource.OFFICIAL,
                    time_factor=factor,
                    kind=self.kind.value,
                    cause=self.cause.value,
                    update_id=str(self.id),
                    road_name=name,
                    updated_at=self.updated_at,
                    blocks_overlaps=self.kind == RoadUpdateKind.CLOSED and segment.span is None,
                    span=segment.span,
                )
            )
        return result

    def snapshot(self) -> dict[str, Any]:
        """JSON form stored in the history table."""
        return {
            "kind": self.kind.value,
            "cause": self.cause.value,
            "segments": [s.as_json() for s in self.segments],
            "allowed_vehicles": sorted(v.value for v in self.allowed_vehicles),
            "slowdown_factor": self.slowdown_factor,
            "starts_at": self.starts_at.isoformat(),
            "expected_end_at": self.expected_end_at.isoformat() if self.expected_end_at else None,
            "ended_at": self.ended_at.isoformat() if self.ended_at else None,
            "note": self.note,
            "road_names": list(self.road_names),
            "version": self.version,
        }


def _from_row(row: RoadUpdate) -> OfficialUpdate:
    return OfficialUpdate(
        id=row.id,
        municipality_id=row.municipality_id,
        kind=RoadUpdateKind(row.kind),
        cause=RoadUpdateCause(row.cause),
        segments=tuple(
            Segment(
                item["stretch_id"],
                RoadUpdateDirection(item["direction"]),
                float(item["from_m"]) if item.get("from_m") is not None else None,
                float(item["to_m"]) if item.get("to_m") is not None else None,
            )
            for item in row.segments
        ),
        allowed_vehicles=frozenset(Vehicle(v) for v in row.allowed_vehicles or []),
        slowdown_factor=row.slowdown_factor,
        starts_at=row.starts_at,
        expected_end_at=row.expected_end_at,
        ended_at=row.ended_at,
        note=row.note,
        road_names=tuple(row.road_names or ()),
        geometry=row.geometry,
        created_by=row.created_by,
        updated_by=row.updated_by,
        created_at=row.created_at,
        updated_at=row.updated_at,
        version=row.version,
        import_version=row.import_version,
    )


@dataclass
class Draft:
    """Fields an official sets; validated by :func:`validate`."""

    kind: RoadUpdateKind
    cause: RoadUpdateCause
    segments: list[Segment]
    allowed_vehicles: frozenset[Vehicle] = frozenset()
    slowdown_factor: float | None = None
    starts_at: datetime | None = None
    expected_end_at: datetime | None = None
    note: str | None = None
    #: The official has seen that the selection is longer than ``LONG_CLOSURE_M``.
    confirm_long: bool = False


#: A selection longer than this needs a second confirmation.
LONG_CLOSURE_M = 1000.0
#: Shortest part that can be selected, metres.
MIN_SPAN_M = 1.0


def selected_length_m(segments: Sequence[Segment], network: RoadNetwork) -> float:
    total = 0.0
    for s in segments:
        length = network.stretches[network.stretch_index[s.stretch_id]].length_m
        total += length if s.span is None else s.span[1] - s.span[0]
    return total


def validate(draft: Draft, network: RoadNetwork, now: datetime, *, creating: bool) -> Draft:
    def bad(message: str) -> RoadUpdateError:
        return RoadUpdateError(422, "INVALID_ROAD_UPDATE", message)

    if not draft.segments:
        raise bad("Select at least one road stretch.")
    if len(draft.segments) > MAX_SEGMENTS:
        raise bad(f"Select at most {MAX_SEGMENTS} stretches in one update.")
    seen: set[str] = set()
    for segment in draft.segments:
        if segment.stretch_id in seen:
            raise bad("A stretch is selected twice.")
        seen.add(segment.stretch_id)
        if segment.stretch_id not in network.stretch_index:
            raise bad("A selected stretch isn't on the current map. Select it again.")
        if draft.kind == RoadUpdateKind.ONE_WAY and segment.direction == RoadUpdateDirection.BOTH:
            raise bad("For a one-way update, choose which direction stays open.")
        if (segment.from_m is None) != (segment.to_m is None):
            raise bad("A part of a road needs both a start and an end.")
        if segment.span is not None:
            length = network.stretches[network.stretch_index[segment.stretch_id]].length_m
            low, high = segment.span
            if low < -0.5 or high > length + 0.5:
                raise bad("The selected part is outside the road. Select it again.")
            if high - low < MIN_SPAN_M:
                raise bad("The selected part is too short (under 1 m). Move the start or end.")
    allowed = draft.allowed_vehicles
    if draft.kind == RoadUpdateKind.VEHICLE_RESTRICTION:
        if not allowed or allowed == ALL_VEHICLES:
            raise bad("Choose which vehicles may still use the road (not none, not all).")
    else:
        allowed = frozenset()
    factor = draft.slowdown_factor
    if draft.kind == RoadUpdateKind.SLOW:
        factor = 2.0 if factor is None else factor
        if not 1.1 <= factor <= 10:
            raise bad("For a slow road, travel takes between 1.1 and 10 times as long.")
    else:
        factor = None
    # A part that covers a whole stretch is saved as the whole stretch.
    segments = []
    for segment in draft.segments:
        length = network.stretches[network.stretch_index[segment.stretch_id]].length_m
        if segment.span is not None and segment.span[0] <= 0.5 and segment.span[1] >= length - 0.5:
            segment = replace(segment, from_m=None, to_m=None)
        elif segment.span is not None:
            segment = replace(
                segment,
                from_m=max(0.0, segment.span[0]),
                to_m=min(length, segment.span[1]),
            )
        segments.append(segment)
    draft = replace(draft, segments=segments)
    if selected_length_m(segments, network) > LONG_CLOSURE_M and not draft.confirm_long:
        raise RoadUpdateError(
            409,
            "LONG_CLOSURE_NEEDS_CONFIRMATION",
            f"This selection is {selected_length_m(segments, network):.0f} m long. "
            "Confirm that you mean to cover more than 1 km.",
        )
    starts = draft.starts_at or now
    if starts.tzinfo is None:
        raise bad("Times need a time zone.")
    if creating and starts < now - timedelta(hours=24):
        raise bad("The start can't be more than a day in the past.")
    if starts > now + timedelta(days=settings.road_updates_max_lead_days):
        raise bad(
            f"A planned update can start at most {settings.road_updates_max_lead_days} days ahead."
        )
    end = draft.expected_end_at
    if end is not None:
        if end.tzinfo is None:
            raise bad("Times need a time zone.")
        if end <= starts:
            raise bad("The expected end must be after the start.")
        if creating and end <= now:
            raise bad("The expected end is already in the past.")
    note = (draft.note or "").strip() or None
    if note and len(note) > 1000:
        raise bad("Keep the note under 1000 characters.")
    return replace(
        draft,
        allowed_vehicles=allowed,
        slowdown_factor=factor,
        starts_at=starts,
        expected_end_at=end,
        note=note,
    )


def describe_selection(
    network: RoadNetwork, segments: Sequence[Segment]
) -> tuple[list[str], dict[str, Any]]:
    """Road names and a GeoJSON snapshot (lines drawn in the selected direction)."""
    names: dict[str, None] = {}
    lines: list[list[list[float]]] = []
    for segment in segments:
        index = network.stretch_index[segment.stretch_id]
        names[network.road_name(index)] = None
        if segment.span is None:
            coords = [[lon, lat] for lon, lat in network.stretches[index].coords]
        else:  # only the selected part
            coords = [
                [p.longitude, p.latitude]
                for p in network._slice(network.stretches[index], *segment.span)
            ]
        if segment.direction == RoadUpdateDirection.BACKWARD:
            coords.reverse()
        lines.append(coords)
    return list(names), {"type": "MultiLineString", "coordinates": lines}


# ---------------------------------------------------------------------- store

Listener = Callable[[], Awaitable[None]]


def fits_current_map(segments: Sequence[Segment], network: RoadNetwork) -> bool:
    """Every stretch is on the loaded map, and every part-closure still fits inside it.

    A stretch can come back shorter after the roads are imported again; a stored span past
    its new end no longer marks the same place, so the update is flagged for a recheck."""
    for segment in segments:
        index = network.stretch_index.get(segment.stretch_id)
        if index is None:
            return False
        if segment.span is not None and segment.span[1] > network.stretches[index].length_m + 0.5:
            return False
    return True


def find_overlap(
    draft: Draft, others: Iterable[OfficialUpdate], exclude: uuid.UUID | None, now: datetime
) -> OfficialUpdate | None:
    """The first other update on the same road at the same time as ``draft``, if any."""
    assert draft.starts_at is not None
    end = draft.expected_end_at
    for other in others:
        if other.id == exclude or other.status(now) == RoadUpdateStatus.ENDED:
            continue
        o_end = other.effective_end
        if (end is not None and other.starts_at >= end) or (
            o_end is not None and o_end <= draft.starts_at
        ):
            continue  # not at the same time
        for mine in draft.segments:
            for theirs in other.segments:
                if mine.stretch_id != theirs.stretch_id:
                    continue
                a, b = mine.span, theirs.span
                if a is None or b is None or (a[0] < b[1] - 0.5 and b[0] < a[1] - 0.5):
                    return other
    return None


@dataclass
class RoadUpdateStore:
    """In-memory copy of ``road_updates``, reloaded from the database.

    Writes go to the database first; the cache is updated from the committed
    row and listeners (the live trip checker) are told straight away.
    """

    session_factory: Callable[[], Any]
    updates: dict[uuid.UUID, OfficialUpdate] = field(default_factory=dict)
    version: int = 0
    _loaded_at: float = field(default=-1e9, init=False)
    _listeners: list[Listener] = field(default_factory=list, init=False)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, init=False)

    @classmethod
    def for_database(cls) -> RoadUpdateStore:
        from app.infrastructure.database import get_session_factory

        return cls(session_factory=lambda: get_session_factory()())

    @classmethod
    def from_factory(cls, factory: async_sessionmaker[AsyncSession]) -> RoadUpdateStore:
        return cls(session_factory=factory)

    def subscribe(self, listener: Listener) -> None:
        self._listeners.append(listener)

    async def _notify(self) -> None:
        for listener in list(self._listeners):
            try:
                await listener()
            except Exception:  # a broken listener must not undo a saved update
                logger.exception("Road update listener failed")

    async def ensure_fresh(self) -> None:
        if time.monotonic() - self._loaded_at < settings.road_updates_refresh_seconds:
            return
        async with self._lock:
            if time.monotonic() - self._loaded_at < settings.road_updates_refresh_seconds:
                return
            await self.reload()

    async def reload(self) -> bool:
        """Read every update that hasn't ended long ago. Returns True if anything changed."""
        horizon = datetime.now(tz=UTC) - timedelta(days=30)
        async with self.session_factory() as db:
            rows = (
                (
                    await db.execute(
                        select(RoadUpdate).where(
                            (RoadUpdate.ended_at.is_(None)) | (RoadUpdate.ended_at > horizon)
                        )
                    )
                )
                .scalars()
                .all()
            )
        fresh = {row.id: _from_row(row) for row in rows}
        self._loaded_at = time.monotonic()
        changed = {k: v.version for k, v in fresh.items()} != {
            k: v.version for k, v in self.updates.items()
        }
        if changed:
            self.updates = fresh
            self.version += 1
            await self._notify()
        return changed

    def effects(self) -> list[StretchEffect]:
        """Effects of every cached update; each only applies inside its own time window."""
        return [effect for update in self.updates.values() for effect in update.effects()]

    async def _apply(self, row: RoadUpdate) -> OfficialUpdate:
        update = _from_row(row)
        self.updates[update.id] = update
        self.version += 1
        await self._notify()
        return update

    # ------------------------------------------------------------------ writes

    async def create(
        self,
        db: AsyncSession,
        actor: Principal,
        draft: Draft,
        network: RoadNetwork,
        municipality_id: uuid.UUID | None = None,
    ) -> OfficialUpdate:
        now = datetime.now(tz=UTC)
        draft = validate(draft, network, now, creating=True)
        owner = _owner_municipality(actor, municipality_id)
        names, geometry = describe_selection(network, draft.segments)
        await _check_boundary(db, owner, geometry)
        await _check_wards(db, actor, geometry)
        assert draft.starts_at is not None
        await self._check_overlaps(db, draft, None, now)
        row = RoadUpdate(
            id=uuid.uuid4(),
            municipality_id=owner,
            kind=draft.kind.value,
            cause=draft.cause.value,
            segments=[s.as_json() for s in draft.segments],
            allowed_vehicles=sorted(v.value for v in draft.allowed_vehicles),
            slowdown_factor=draft.slowdown_factor,
            starts_at=draft.starts_at,
            expected_end_at=draft.expected_end_at,
            ended_at=None,
            note=draft.note,
            road_names=names,
            geometry=geometry,
            import_version=network.info.import_version,
            created_by=actor.user_id,
            updated_by=actor.user_id,
            created_at=now,
            updated_at=now,
            version=1,
        )
        db.add(row)
        await db.flush()
        db.add(
            RoadUpdateEvent(
                road_update_id=row.id,
                action=RoadUpdateAction.CREATED.value,
                actor_id=actor.user_id,
                at=now,
                before=None,
                after=_from_row(row).snapshot(),
            )
        )
        await db.commit()
        return await self._apply(row)

    async def _check_overlaps(
        self, db: AsyncSession, draft: Draft, exclude: uuid.UUID | None, now: datetime
    ) -> None:
        """Refuse a second update on road that another update already covers at the same time.

        Read from the database under a lock held until this transaction ends, not from this
        process's copy: two officials saving at once, or two API processes, would otherwise
        both see the road free."""
        assert draft.starts_at is not None
        await db.execute(text("SELECT pg_advisory_xact_lock(hashtext('civix:road_updates'))"))
        rows = (
            await db.execute(
                select(RoadUpdate).where(
                    RoadUpdate.ended_at.is_(None),
                    (RoadUpdate.expected_end_at.is_(None)) | (RoadUpdate.expected_end_at > now),
                )
            )
        ).scalars()
        clash = find_overlap(draft, (_from_row(row) for row in rows.all()), exclude, now)
        if clash is not None:
            road = ", ".join(clash.road_names) or "this road"
            raise RoadUpdateError(
                409,
                "OVERLAPS_EXISTING",
                f"Part of this selection already has an update on {road}. "
                "Edit or end that one instead.",
            )

    async def _locked(
        self, db: AsyncSession, actor: Principal, update_id: uuid.UUID, version: int | None
    ) -> RoadUpdate:
        row = (
            await db.execute(select(RoadUpdate).where(RoadUpdate.id == update_id).with_for_update())
        ).scalar_one_or_none()
        if row is None:
            raise RoadUpdateError(404, "NOT_FOUND", "That road update doesn't exist.")
        if actor.role is not UserRole.SYSTEM_ADMIN and row.municipality_id != actor.municipality_id:
            raise RoadUpdateError(
                403, "OTHER_MUNICIPALITY", "This road update belongs to another municipality."
            )
        if version is not None and row.version != version:
            raise RoadUpdateError(
                409,
                "CHANGED_SINCE_LOADED",
                "Someone changed this update after you opened it. Reload and try again.",
            )
        return row

    async def _save(
        self,
        db: AsyncSession,
        actor: Principal,
        row: RoadUpdate,
        before: dict[str, Any],
        action: RoadUpdateAction,
        reason: str | None,
        now: datetime,
    ) -> OfficialUpdate:
        row.updated_by = actor.user_id
        row.updated_at = now
        row.version += 1
        db.add(
            RoadUpdateEvent(
                road_update_id=row.id,
                action=action.value,
                actor_id=actor.user_id,
                at=now,
                before=before,
                after=_from_row(row).snapshot(),
                reason=(reason or "").strip()[:1000] or None,
            )
        )
        await db.commit()
        return await self._apply(row)

    async def edit(
        self,
        db: AsyncSession,
        actor: Principal,
        update_id: uuid.UUID,
        changes: dict[str, Any],
        network: RoadNetwork,
        version: int | None,
        reason: str | None = None,
    ) -> OfficialUpdate:
        now = datetime.now(tz=UTC)
        row = await self._locked(db, actor, update_id, version)
        current = _from_row(row)
        if current.status(now) == RoadUpdateStatus.ENDED:
            raise RoadUpdateError(
                409, "ALREADY_ENDED", "This update has ended. Create a new one instead."
            )
        draft = Draft(
            kind=changes.get("kind", current.kind),
            cause=changes.get("cause", current.cause),
            segments=list(changes.get("segments", current.segments)),
            allowed_vehicles=frozenset(changes.get("allowed_vehicles", current.allowed_vehicles)),
            slowdown_factor=changes.get("slowdown_factor", current.slowdown_factor),
            starts_at=changes.get("starts_at", current.starts_at),
            expected_end_at=changes.get("expected_end_at", current.expected_end_at),
            note=changes.get("note", current.note),
            confirm_long=bool(changes.get("confirm_long", False)),
        )
        if (
            "starts_at" in changes
            and current.status(now) == RoadUpdateStatus.ACTIVE
            and draft.starts_at != current.starts_at
        ):
            raise RoadUpdateError(
                409, "ALREADY_STARTED", "This update has already started; its start can't move."
            )
        if draft.expected_end_at is not None and draft.expected_end_at <= now:
            raise RoadUpdateError(
                422, "INVALID_ROAD_UPDATE", "To stop it now, use End now instead."
            )
        draft = validate(draft, network, now, creating=False)
        before = current.snapshot()
        names, geometry = describe_selection(network, draft.segments)
        await _check_boundary(db, row.municipality_id, geometry)
        await _check_wards(db, actor, geometry)
        await self._check_overlaps(db, draft, row.id, now)
        row.kind = draft.kind.value
        row.cause = draft.cause.value
        row.segments = [s.as_json() for s in draft.segments]
        row.allowed_vehicles = sorted(v.value for v in draft.allowed_vehicles)
        row.slowdown_factor = draft.slowdown_factor
        assert draft.starts_at is not None
        row.starts_at = draft.starts_at
        row.expected_end_at = draft.expected_end_at
        row.note = draft.note
        row.road_names = names
        row.geometry = geometry
        return await self._save(db, actor, row, before, RoadUpdateAction.EDITED, reason, now)

    async def end_now(
        self,
        db: AsyncSession,
        actor: Principal,
        update_id: uuid.UUID,
        version: int | None,
        reason: str | None = None,
    ) -> OfficialUpdate:
        now = datetime.now(tz=UTC)
        row = await self._locked(db, actor, update_id, version)
        await _check_wards(db, actor, row.geometry)
        current = _from_row(row)
        if current.status(now) == RoadUpdateStatus.ENDED:
            raise RoadUpdateError(409, "ALREADY_ENDED", "This update has already ended.")
        before = current.snapshot()
        row.ended_at = now
        return await self._save(db, actor, row, before, RoadUpdateAction.ENDED_EARLY, reason, now)

    async def extend(
        self,
        db: AsyncSession,
        actor: Principal,
        update_id: uuid.UUID,
        new_end: datetime,
        version: int | None,
        reason: str | None = None,
    ) -> OfficialUpdate:
        now = datetime.now(tz=UTC)
        row = await self._locked(db, actor, update_id, version)
        await _check_wards(db, actor, row.geometry)
        current = _from_row(row)
        if current.ended_at is not None:
            raise RoadUpdateError(
                409, "ALREADY_ENDED", "This update was ended early. Create a new one instead."
            )
        if new_end.tzinfo is None or new_end <= now or new_end <= current.starts_at:
            raise RoadUpdateError(422, "INVALID_ROAD_UPDATE", "The new end must be in the future.")
        if current.expected_end_at is not None and new_end <= current.expected_end_at:
            raise RoadUpdateError(
                422, "INVALID_ROAD_UPDATE", "To end it sooner, edit it or use End now."
            )
        before = current.snapshot()
        row.expected_end_at = new_end
        return await self._save(db, actor, row, before, RoadUpdateAction.EXTENDED, reason, now)

    # ------------------------------------------------------------------ reads

    def visible_to(self, actor: Principal) -> list[OfficialUpdate]:
        items: Iterable[OfficialUpdate] = self.updates.values()
        if actor.role is not UserRole.SYSTEM_ADMIN:
            items = [u for u in items if u.municipality_id == actor.municipality_id]
        return sorted(items, key=lambda u: u.starts_at, reverse=True)

    async def list_for(
        self, db: AsyncSession, actor: Principal, include_old_ended: bool = False
    ) -> list[tuple[OfficialUpdate, str | None, str | None]]:
        """Updates with creator and last editor names (officials only, never public)."""
        query = select(RoadUpdate)
        if actor.role is not UserRole.SYSTEM_ADMIN:
            query = query.where(RoadUpdate.municipality_id == actor.municipality_id)
        if not include_old_ended:
            horizon = datetime.now(tz=UTC) - timedelta(days=30)
            query = query.where((RoadUpdate.ended_at.is_(None)) | (RoadUpdate.ended_at > horizon))
        rows = (await db.execute(query.order_by(RoadUpdate.starts_at.desc()))).scalars().all()
        names = await _user_names(db, {r.created_by for r in rows} | {r.updated_by for r in rows})
        return [(_from_row(r), names.get(r.created_by), names.get(r.updated_by)) for r in rows]

    async def history(
        self, db: AsyncSession, actor: Principal, update_id: uuid.UUID
    ) -> list[dict[str, Any]]:
        row = await db.get(RoadUpdate, update_id)
        if row is None:
            raise RoadUpdateError(404, "NOT_FOUND", "That road update doesn't exist.")
        if actor.role is not UserRole.SYSTEM_ADMIN and row.municipality_id != actor.municipality_id:
            raise RoadUpdateError(
                403, "OTHER_MUNICIPALITY", "This road update belongs to another municipality."
            )
        events = (
            (
                await db.execute(
                    select(RoadUpdateEvent)
                    .where(RoadUpdateEvent.road_update_id == update_id)
                    .order_by(RoadUpdateEvent.id)
                )
            )
            .scalars()
            .all()
        )
        names = await _user_names(db, {e.actor_id for e in events})
        return [
            {
                "action": e.action,
                "at": e.at,
                "by": names.get(e.actor_id),
                "before": e.before,
                "after": e.after,
                "reason": e.reason,
            }
            for e in events
        ]


def _owner_municipality(actor: Principal, requested: uuid.UUID | None) -> uuid.UUID:
    if actor.role is UserRole.SYSTEM_ADMIN:
        if requested is None:
            raise RoadUpdateError(
                422, "MUNICIPALITY_REQUIRED", "As an administrator, choose the municipality."
            )
        return requested
    if actor.municipality_id is None:
        raise RoadUpdateError(
            403, "NO_MUNICIPALITY", "Your account isn't linked to a municipality."
        )
    if requested is not None and requested != actor.municipality_id:
        raise RoadUpdateError(
            403, "OTHER_MUNICIPALITY", "You can only add updates for your own municipality."
        )
    return actor.municipality_id


async def _check_boundary(
    db: AsyncSession, municipality_id: uuid.UUID, geometry: dict[str, Any]
) -> None:
    """When the municipality has a boundary, every stretch must touch it."""
    municipality = await db.get(Municipality, municipality_id)
    if municipality is None:
        raise RoadUpdateError(422, "UNKNOWN_MUNICIPALITY", "That municipality doesn't exist.")
    lines = [{"type": "LineString", "coordinates": c} for c in geometry["coordinates"]]
    outside = (
        await db.execute(
            text(
                """
                SELECT count(*) FROM municipalities m,
                    jsonb_array_elements(CAST(:lines AS jsonb)) AS line
                WHERE m.id = :mid AND m.boundary IS NOT NULL
                  AND NOT ST_Intersects(
                      m.boundary, ST_SetSRID(ST_GeomFromGeoJSON(line.value::text), 4326))
                """
            ),
            {"lines": json.dumps(lines), "mid": municipality_id},
        )
    ).scalar_one()
    if outside:
        raise RoadUpdateError(
            403,
            "OUTSIDE_MUNICIPALITY",
            f"{outside} selected stretch(es) are outside {municipality.name}.",
        )


async def _check_wards(db: AsyncSession, actor: Principal, geometry: dict[str, Any]) -> None:
    """A ward-limited account can only touch roads that lie wholly inside its wards.

    COALESCE: with none of the account's wards left in the table the union is NULL, and
    NOT NULL is NULL, which would count no road as outside."""
    if not actor.ward_ids:
        return
    lines = [{"type": "LineString", "coordinates": c} for c in geometry["coordinates"]]
    outside = (
        await db.execute(
            text(
                """
                SELECT count(*) FROM jsonb_array_elements(CAST(:lines AS jsonb)) AS line
                WHERE NOT COALESCE(ST_Covers(
                    (SELECT ST_Union(w.geometry) FROM wards w
                     WHERE w.id = ANY(CAST(:wards AS uuid[]))),
                    ST_SetSRID(ST_GeomFromGeoJSON(line.value::text), 4326)), false)
                """
            ),
            {"lines": json.dumps(lines), "wards": [str(w) for w in sorted(actor.ward_ids)]},
        )
    ).scalar_one()
    if outside:
        raise RoadUpdateError(
            403, "OUTSIDE_WARDS", "That road is outside the wards your account covers."
        )


async def _user_names(db: AsyncSession, ids: set[uuid.UUID]) -> dict[uuid.UUID, str | None]:
    if not ids:
        return {}
    rows = (await db.execute(select(User.id, User.display_name).where(User.id.in_(ids)))).all()
    return {row[0]: row[1] for row in rows}
