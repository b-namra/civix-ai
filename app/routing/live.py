"""Open trips and the reroute decision.

When the route page shows a route, it opens a live trip: an event stream
(Server-Sent Events) or, if that fails, a status poll every few seconds. The
server re-checks every open trip

* as soon as an official saves, edits, ends or extends a road update,
* every ``live_trip_check_seconds`` (closures that start or end on their own),
* when the page reports a new position.

The reroute decision
--------------------
1. Work out where the traveller is: the last reported position projected onto
   the route, plus the time since; or, without a position, the time since
   departure. Everything before that point is behind them and ignored.
2. For each road still ahead, ask the shared condition interface whether it
   is passable *at the time the traveller will reach it*. This is the same
   question the planner asks, so planning and rerouting can't disagree.
3. If a road ahead is blocked, always warn. Plan from the current position:
   offer the new route with the old and new arrival times, or, if nothing is
   open, say so and give the earliest time a route opens. The old route is
   then shown as blocked, never as usable, until the traveller accepts the new
   one or the road reopens.
4. If nothing ahead is blocked but conditions changed (a slowdown ahead, or a
   closure elsewhere ended), plan again and offer the new route only when it
   saves at least ``reroute_min_gain_seconds`` *and* ``reroute_min_gain_fraction``
   of the remaining time. Small gains are ignored, so the route doesn't flicker.
"""

from __future__ import annotations

import asyncio
import logging
import math
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from app.infrastructure.config import settings
from app.routing.conditions import RoadConditions, StretchCondition
from app.routing.network import RoadNetwork, RoutingError, _seg_len, describe_effect
from app.routing.trip_store import TripStore
from app.routing.types import CalculatedRoute, RoutePoint

logger = logging.getLogger(__name__)

Replanner = Callable[[RoutePoint, CalculatedRoute, datetime], Awaitable[CalculatedRoute]]
Context = Callable[[], Awaitable[tuple[RoadNetwork, RoadConditions]]]


@dataclass
class Blockage:
    road: str
    message: str
    cause: str | None
    kind: str | None
    update_id: str | None
    expected_end_at: datetime | None
    segment_id: str | None
    seconds_ahead: float  # how far ahead the blocked road is, in travel time

    def as_dict(self) -> dict[str, Any]:
        return {
            "road": self.road,
            "message": self.message,
            "cause": self.cause,
            "kind": self.kind,
            "update_id": self.update_id,
            "expected_end_at": self.expected_end_at.isoformat() if self.expected_end_at else None,
            "segment_id": self.segment_id,
            "seconds_ahead": round(self.seconds_ahead),
        }


@dataclass
class Proposal:
    id: str
    kind: str  # BLOCKED_AHEAD, FASTER_ROUTE or NO_ROUTE
    message: str
    created_at: datetime
    signature: str
    blockage: Blockage | None = None
    route: CalculatedRoute | None = None
    old_eta: datetime | None = None
    new_eta: datetime | None = None
    old_remaining_s: float | None = None
    new_remaining_s: float | None = None
    retry_after: datetime | None = None


@dataclass
class Trip:
    id: str
    route: CalculatedRoute
    position: RoutePoint | None = None
    position_at: datetime | None = None
    position_progress_s: float = 0.0
    state: str = "OK"  # OK, BLOCKED_AHEAD or NO_ROUTE
    blockage: Blockage | None = None
    proposal: Proposal | None = None
    kept: set[str] = field(default_factory=set)
    checked_at: datetime | None = None
    checked_version: str | None = None
    check_ms: float = 0.0
    revision: int = 0

    # ------------------------------------------------------------------ progress

    def progress_s(self, now: datetime) -> float:
        """Seconds of the route already travelled (estimated)."""
        if self.position_at is not None:
            value = self.position_progress_s + (now - self.position_at).total_seconds()
        elif self.route.depart_at is not None:
            value = (now - self.route.depart_at).total_seconds()
        else:
            value = 0.0
        return max(0.0, min(value, self.route.duration_seconds))

    def eta(self, now: datetime) -> datetime:
        return now + timedelta(seconds=self.route.duration_seconds - self.progress_s(now))

    def bump(self) -> None:
        """Mark a change the traveller should see (the store tells their event streams)."""
        self.revision += 1


def project(route: CalculatedRoute, point: RoutePoint) -> tuple[float, RoutePoint, float]:
    """(seconds along the route, nearest point on it, distance to it in metres)."""
    best = (math.inf, 0, 0.0, route.coordinates[0] if route.coordinates else point)
    cos_lat = math.cos(math.radians(point.latitude))
    along = 0.0
    for index, (a, b) in enumerate(zip(route.coordinates, route.coordinates[1:], strict=False)):
        ax, ay = a.longitude * cos_lat, a.latitude
        bx, by = b.longitude * cos_lat, b.latitude
        px, py = point.longitude * cos_lat, point.latitude
        dx, dy = bx - ax, by - ay
        length_sq = dx * dx + dy * dy
        t = (
            0.0
            if length_sq == 0
            else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length_sq))
        )
        near = RoutePoint(
            a.latitude + t * (b.latitude - a.latitude),
            a.longitude + t * (b.longitude - a.longitude),
        )
        distance = _seg_len((point.longitude, point.latitude), (near.longitude, near.latitude))
        segment = _seg_len((a.longitude, a.latitude), (b.longitude, b.latitude))
        if distance < best[0]:
            best = (distance, index, along + t * segment, near)
        along += segment
    distance_m, _, along_m, near = best
    # Distance along the route -> seconds, edge by edge.
    covered = 0.0
    for index, edge in enumerate(route.edges):
        if along_m <= covered + edge.length_m or index == len(route.edges) - 1:
            share = 0.0 if edge.length_m == 0 else (along_m - covered) / edge.length_m
            start, end = route.edge_start_s[index], route.edge_end_s[index]
            return start + max(0.0, min(1.0, share)) * (end - start), near, distance_m
        covered += edge.length_m
    return 0.0, near, distance_m


def point_at(route: CalculatedRoute, seconds: float) -> RoutePoint:
    """Point on the route reached after ``seconds`` of travel."""
    if not route.edges or seconds <= 0:
        return route.snapped_origin or route.coordinates[0]
    for index, edge in enumerate(route.edges):
        start, end = route.edge_start_s[index], route.edge_end_s[index]
        if seconds <= end or index == len(route.edges) - 1:
            share = 0.0 if end <= start else min(1.0, (seconds - start) / (end - start))
            points = edge.geometry
            total = sum(
                _seg_len((a.longitude, a.latitude), (b.longitude, b.latitude))
                for a, b in zip(points, points[1:], strict=False)
            )
            target, walked = share * total, 0.0
            for a, b in zip(points, points[1:], strict=False):
                step = _seg_len((a.longitude, a.latitude), (b.longitude, b.latitude))
                if walked + step >= target and step > 0:
                    t = (target - walked) / step
                    return RoutePoint(
                        a.latitude + t * (b.latitude - a.latitude),
                        a.longitude + t * (b.longitude - a.longitude),
                    )
                walked += step
            return points[-1]
    return route.coordinates[-1]


def first_blocked_ahead(
    trip: Trip, network: RoadNetwork, board: RoadConditions, now: datetime
) -> tuple[Blockage | None, float]:
    """The first road ahead that is blocked when the traveller reaches it, and the
    remaining travel time on the current route under today's conditions."""
    route = trip.route
    progress = trip.progress_s(now)
    remaining = 0.0
    seconds = network.e_seconds[route.vehicle]
    for index, edge_index in enumerate(route.edge_index):
        start, end = route.edge_start_s[index], route.edge_end_s[index]
        if end <= progress:
            continue  # already behind the traveller
        # The traveller reaches this road after the roads between here and it.
        reach = now.timestamp() + remaining
        state: StretchCondition = board.edge_condition(edge_index, reach, route.vehicle)
        if not state.passable:
            effect = state.effect
            road = route.edges[index].name or network.road_name(network.e_stretch[edge_index])
            return (
                Blockage(
                    road=road,
                    message=(
                        f"{road} ahead is {describe_effect(effect, route.vehicle)}."
                        if effect
                        else f"{road} ahead is closed."
                    ),
                    cause=effect.cause if effect else None,
                    kind=effect.kind if effect else None,
                    update_id=effect.update_id if effect else None,
                    expected_end_at=effect.ends_at if effect else None,
                    segment_id=route.edges[index].physical_segment_id,
                    seconds_ahead=remaining,
                ),
                remaining,
            )
        net_edge = network.edges[edge_index]
        fraction = route.edges[index].length_m / net_edge.length_m if net_edge.length_m else 0.0
        part = 1.0 if start >= progress or end <= start else (end - progress) / (end - start)
        remaining += seconds[edge_index] * fraction * part * state.time_factor
    return None, remaining


class LiveTrips:
    """Decides when to warn open trips. The trips themselves live in a
    :class:`~app.routing.trip_store.TripStore` (Redis in live mode), so every
    API worker sees the same trips and a restart doesn't lose them.

    Each change happens under the trip's lock: read, change, save, then tell
    the trip's event streams if the traveller should see something new.
    """

    def __init__(self, context: Context, replan: Replanner, store: TripStore) -> None:
        self._context = context
        self._replan = replan
        self.store = store
        self._lock = asyncio.Lock()
        self._again = False

    async def _save(self, trip: Trip, revision_before: int) -> Trip:
        await self.store.put_trip(trip)
        if trip.revision != revision_before:
            await self.store.publish(trip.id, trip.revision)
        return trip

    async def get(self, trip_id: str) -> Trip | None:
        return await self.store.get_trip(trip_id)

    async def open(self, route: CalculatedRoute) -> Trip:
        async with self.store.lock(route.id):
            trip = await self.store.get_trip(route.id)
            if trip is None:
                trip = Trip(id=route.id, route=route)
                await self.store.put_trip(trip)
            else:
                await self.store.touch(trip.id)
            return trip

    async def check_all(self) -> None:
        """Re-check every open trip. Calls that arrive mid-run cause one more run."""
        if self._lock.locked():
            self._again = True
            return
        async with self._lock:
            while True:
                self._again = False
                for trip_id in await self.store.trip_ids():
                    try:
                        # Another worker checking this trip right now covers it.
                        await self.check(trip_id, wait=False)
                    except Exception:
                        logger.exception("Live trip check failed for %s", trip_id)
                if not self._again:
                    break

    async def report_position(
        self, trip: Trip | str, point: RoutePoint, now: datetime
    ) -> tuple[Trip, float]:
        trip_id = trip if isinstance(trip, str) else trip.id
        async with self.store.lock(trip_id):
            current = await self._require(trip_id)
            progress, _, off_route_m = project(current.route, point)
            current.position, current.position_at = point, now
            current.position_progress_s = progress
            return await self._check_locked(current, force=True), off_route_m

    async def check(
        self, trip: Trip | str, *, force: bool = False, wait: bool = True, fresh: bool = False
    ) -> Trip:
        """Re-check one trip. ``fresh`` forgets dismissed warnings first;
        ``wait=False`` skips a trip another worker is changing right now."""
        trip_id = trip if isinstance(trip, str) else trip.id
        async with self.store.lock(trip_id, wait=wait) as got:
            current = await self._require(trip_id)
            if not got:
                return current
            if fresh:
                current.kept.clear()
                current.proposal = None
            return await self._check_locked(current, force=force)

    async def _require(self, trip_id: str) -> Trip:
        current = await self.store.get_trip(trip_id)
        if current is None:
            raise KeyError(trip_id)
        return current

    async def _check_locked(self, trip: Trip, *, force: bool = False) -> Trip:
        revision = trip.revision
        await self._decide(trip, force=force)
        return await self._save(trip, revision)

    async def _decide(self, trip: Trip, *, force: bool = False) -> None:
        started = time.perf_counter()
        now = datetime.now(tz=UTC)
        network, board = await self._context()
        if trip.route.provenance.get("import_version") != network.info.import_version:
            return  # the map changed under this trip; it needs a fresh plan
        changed = force or board.version != trip.checked_version
        blockage, remaining = first_blocked_ahead(trip, network, board, now)
        before = (trip.state, trip.proposal.id if trip.proposal else None)
        if blockage is not None:
            signature = "blocked:" + (blockage.update_id or blockage.segment_id or blockage.road)
            trip.state, trip.blockage = "BLOCKED_AHEAD", blockage
            already = trip.proposal is not None and trip.proposal.signature == signature
            if not already and signature not in trip.kept:
                trip.proposal = await self._blocked_proposal(
                    trip, blockage, remaining, now, signature
                )
                if trip.proposal.kind == "NO_ROUTE":
                    trip.state = "NO_ROUTE"
        else:
            if trip.state != "OK" or (
                trip.proposal is not None and trip.proposal.kind != "FASTER_ROUTE"
            ):
                # The road ahead reopened: the current route is usable again.
                trip.state, trip.blockage, trip.proposal = "OK", None, None
            if changed:
                trip.proposal = await self._faster_proposal(trip, remaining, now, board.version)
        trip.checked_at, trip.checked_version = now, board.version
        trip.check_ms = (time.perf_counter() - started) * 1000
        if (trip.state, trip.proposal.id if trip.proposal else None) != before:
            trip.bump()

    async def _blocked_proposal(
        self, trip: Trip, blockage: Blockage, remaining: float, now: datetime, signature: str
    ) -> Proposal:
        progress = trip.progress_s(now)
        here = point_at(trip.route, progress)
        # ``remaining`` stops at the blocked road; the old arrival is the full route's.
        remaining = max(0.0, trip.route.duration_seconds - progress)
        old_eta = now + timedelta(seconds=remaining)  # if the road were open
        try:
            new = await self._replan(here, trip.route, now)
        except RoutingError as error:
            retry = error.details.get("retry_after")
            return Proposal(
                id=str(uuid.uuid4()),
                kind="NO_ROUTE",
                message=f"{blockage.message} {error}",
                created_at=now,
                signature=signature,
                blockage=blockage,
                old_eta=old_eta,
                old_remaining_s=remaining,
                retry_after=datetime.fromisoformat(retry) if retry else None,
            )
        return Proposal(
            id=str(uuid.uuid4()),
            kind="BLOCKED_AHEAD",
            message=f"{blockage.message} Here is a new route.",
            created_at=now,
            signature=signature,
            blockage=blockage,
            route=new,
            old_eta=old_eta,
            new_eta=now + timedelta(seconds=new.duration_seconds),
            old_remaining_s=remaining,
            new_remaining_s=new.duration_seconds,
        )

    async def _faster_proposal(
        self, trip: Trip, remaining: float, now: datetime, version: str
    ) -> Proposal | None:
        signature = f"faster:{version}"
        if signature in trip.kept or remaining <= 0:
            return trip.proposal if trip.proposal and trip.proposal.kind == "FASTER_ROUTE" else None
        here = point_at(trip.route, trip.progress_s(now))
        try:
            new = await self._replan(here, trip.route, now)
        except RoutingError:
            return None
        gain = remaining - new.duration_seconds
        needed = max(
            settings.reroute_min_gain_seconds, settings.reroute_min_gain_fraction * remaining
        )
        if gain < needed:
            return None
        return Proposal(
            id=str(uuid.uuid4()),
            kind="FASTER_ROUTE",
            message=f"A faster route saves about {round(gain / 60)} minutes.",
            created_at=now,
            signature=signature,
            route=new,
            old_eta=now + timedelta(seconds=remaining),
            new_eta=now + timedelta(seconds=new.duration_seconds),
            old_remaining_s=remaining,
            new_remaining_s=new.duration_seconds,
        )

    async def accept(self, trip: Trip | str, proposal_id: str) -> Trip:
        """Switch to the suggested route, then check it at once."""
        trip_id = trip if isinstance(trip, str) else trip.id
        async with self.store.lock(trip_id):
            current = await self._require(trip_id)
            proposal = current.proposal
            if proposal is None or proposal.id != proposal_id or proposal.route is None:
                raise KeyError("That suggestion is no longer current.")
            revision = current.revision
            current.route = proposal.route
            current.position_at = None
            current.state, current.blockage, current.proposal = "OK", None, None
            current.checked_version = None
            current.bump()
            await self._decide(current, force=True)
            return await self._save(current, revision)

    async def keep(self, trip: Trip | str, proposal_id: str) -> Trip:
        trip_id = trip if isinstance(trip, str) else trip.id
        async with self.store.lock(trip_id):
            current = await self._require(trip_id)
            proposal = current.proposal
            if proposal is None or proposal.id != proposal_id:
                raise KeyError("That suggestion is no longer current.")
            revision = current.revision
            current.kept.add(proposal.signature)
            current.proposal = None  # a blocked route stays marked as blocked
            current.bump()
            return await self._save(current, revision)
