"""Application orchestration for planning, comparison and impact-aware rerouting.

The road network is loaded from PostGIS once and reused. Every
``routing_network_refresh_seconds`` the service checks whether a newer import
exists and reloads only if it does. The 8-point demo network is used only when
``routing_demo_mode`` is explicitly on; with demo mode off and no imported map,
requests fail with ``ROAD_NETWORK_NOT_IMPORTED`` rather than falling back.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from app.domain.enums import (
    EvidenceStatus,
    RoadCondition,
    RoadEvidenceSource,
    RoutingMode,
    Vehicle,
)
from app.infrastructure.config import settings
from app.routing.conditions import RoadConditions, effects_from_evidence
from app.routing.demo import build_demo_topology
from app.routing.engine import InMemoryRoutingEngine, NetworkRoutingEngine, RoutingError
from app.routing.live import LiveTrips
from app.routing.network import NetworkInfo, RoadNetwork
from app.routing.road_updates import RoadUpdateStore
from app.routing.trip_store import InMemoryTripStore, RedisTripStore, TripStore
from app.routing.types import CalculatedRoute, EvidenceRecord, RouteExplanation, RoutePoint

if TYPE_CHECKING:
    from app.roadevidence.store import RoadEvidenceBoard

logger = logging.getLogger(__name__)

MAX_STORED_ROUTES = 1_000
NetworkLoader = Callable[[], Awaitable[RoadNetwork | None]]
VersionCheck = Callable[[], Awaitable[str | None]]


class LiveNetworkProvider:
    """Loads the imported network once, then reloads only when a newer import exists."""

    def __init__(self, load: NetworkLoader, latest_version: VersionCheck) -> None:
        self._load = load
        self._latest_version = latest_version
        self._lock = asyncio.Lock()
        self.network: RoadNetwork | None = None
        self._checked_at = 0.0
        self._task: asyncio.Task[None] | None = None
        #: "idle" (never asked), "loading", "ready", "missing" (no import) or "failed".
        self.state = "idle"

    @property
    def loading(self) -> bool:
        """True while the first load is running or about to run (no map to use yet)."""
        return self.network is None and self.state in ("idle", "loading")

    def start(self) -> None:
        """Begin the first load in the background, once. Callers never wait for it."""
        if self._task is not None or self.network is not None:
            return

        async def run() -> None:
            try:
                await self.get()
            except RoutingError as exc:
                logger.warning("Road network not loaded: %s", exc)

        self._task = asyncio.get_running_loop().create_task(run())

    async def get(self) -> RoadNetwork:
        fresh = time.monotonic() - self._checked_at < settings.routing_network_refresh_seconds
        if self.network is not None and fresh:
            return self.network
        async with self._lock:  # one load at a time, however many callers ask
            fresh = time.monotonic() - self._checked_at < settings.routing_network_refresh_seconds
            if self.network is not None and fresh:
                return self.network
            if self.network is None:
                self.state = "loading"
            try:
                version = await self._latest_version()
                if version is None:
                    self.network = None
                elif self.network is None or self.network.info.import_version != version:
                    self.network = await self._load()
            except Exception as exc:
                if self.network is None:
                    self.state = "failed"
                if self.network is not None:
                    logger.warning("Road network refresh failed; keeping loaded map: %s", exc)
                    self._checked_at = time.monotonic()
                    return self.network
                raise RoutingError(
                    "ROAD_NETWORK_UNAVAILABLE",
                    "The road network couldn't be loaded from the database.",
                ) from exc
            self._checked_at = time.monotonic()
        self.state = "ready" if self.network is not None else "missing"
        if self.network is None:
            raise RoutingError(
                "ROAD_NETWORK_NOT_IMPORTED",
                "No road map has been imported yet. Run "
                "scripts/build_kathmandu_routing_data.py --osm-file <file>.",
            )
        return self.network


class RoutingService:
    """Plans routes over the live road network (or the demo fixture when enabled)."""

    def __init__(
        self,
        engine: NetworkRoutingEngine | None = None,
        *,
        provider: LiveNetworkProvider | None = None,
        updates: RoadUpdateStore | None = None,
        evidence_board: RoadEvidenceBoard | None = None,
        trip_store: TripStore | None = None,
    ) -> None:
        if engine is None and provider is None:
            raise ValueError("RoutingService needs an engine or a network provider")
        self._engine = engine
        self._provider = provider
        self.updates = updates
        #: Citizen reports, photo results and the risk table, judged by the rules in
        #: ``app/roadevidence/rules.py``. Official updates are read from ``updates``.
        # Imported here: the evidence store itself imports routing's condition types.
        from app.roadevidence.store import RoadEvidenceBoard

        self.evidence_board = evidence_board or RoadEvidenceBoard(
            officials=updates.effects if updates is not None else None
        )
        self.evidence_board.subscribe(self._on_updates_changed)
        self.routes: OrderedDict[str, CalculatedRoute] = OrderedDict()
        self.evidence: dict[str, EvidenceRecord] = {}
        self._board: RoadConditions | None = None
        self._board_key: tuple[object, ...] | None = None
        self._board_count = 0
        self._updates_loaded = False
        self.live = LiveTrips(self._live_context, self._replan, trip_store)
        self._tasks: set[asyncio.Task[None]] = set()
        if updates is not None:
            updates.subscribe(self._on_updates_changed)

    async def _on_updates_changed(self) -> None:
        # Re-check open trips in the background so the official's save returns at once.
        task = asyncio.create_task(self.live.check_all())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    @property
    def is_demo(self) -> bool:
        return self._engine is not None and self._engine.network.info.source == "SIMULATED_DEMO"

    async def network(self) -> RoadNetwork:
        if self._engine is not None:
            return self._engine.network
        assert self._provider is not None
        return await self._provider.get()

    def network_now(self) -> RoadNetwork | None:
        """The road network if it is already in memory; never waits and never loads."""
        if self._engine is not None:
            return self._engine.network
        return None if self._provider is None else self._provider.network

    def network_loading(self) -> bool:
        """True while the road network is still being loaded; starts the load if needed."""
        if self._provider is None:
            return False
        if self._provider.network is None:
            self._provider.start()
        return self._provider.loading

    async def engine(self) -> NetworkRoutingEngine:
        if self._engine is not None:
            return self._engine
        return NetworkRoutingEngine(await self.network())

    def _remember(self, route: CalculatedRoute) -> None:
        self.routes[route.id] = route
        while len(self.routes) > MAX_STORED_ROUTES:
            self.routes.popitem(last=False)

    def active_evidence(self) -> list[EvidenceRecord]:
        now = datetime.now(tz=UTC)
        for record in self.evidence.values():
            if record.expires_at <= now and record.status not in {
                EvidenceStatus.REJECTED,
                EvidenceStatus.EXPIRED,
            }:
                record.status = EvidenceStatus.EXPIRED
        return [
            record for record in self.evidence.values() if record.status != EvidenceStatus.EXPIRED
        ]

    async def conditions(self) -> RoadConditions:
        """Official updates plus verified evidence, compiled for the current map.

        Planning, rerouting and the live trip checker all use this one object.
        """
        network = await self.network()
        if self.updates is not None:
            try:
                await self.updates.ensure_fresh()
                self._updates_loaded = True
            except Exception as exc:
                if not self._updates_loaded:
                    raise RoutingError(
                        "ROAD_UPDATES_UNAVAILABLE",
                        "Official road updates couldn't be loaded, so routes can't be trusted.",
                    ) from exc
                logger.warning("Road update refresh failed; using the last copy: %s", exc)
        evidence = self.active_evidence()
        await self.evidence_board.ensure_fresh()
        key = (
            id(network),
            self.updates.version if self.updates is not None else 0,
            self.evidence_board.version,
            tuple(sorted((r.id, r.status.value, r.expires_at) for r in evidence)),
        )
        if self._board is None or key != self._board_key:
            effects = self.updates.effects() if self.updates is not None else []
            effects += effects_from_evidence(evidence)
            effects += self.evidence_board.effects()
            self._board_count += 1
            self._board = RoadConditions(network, effects, version=str(self._board_count))
            self._board_key = key
        return self._board

    async def _live_context(self) -> tuple[RoadNetwork, RoadConditions]:
        board = await self.conditions()
        return board.network, board

    async def plan(
        self,
        origin: RoutePoint,
        destination: RoutePoint,
        mode: RoutingMode,
        frame: str = "NOW",
        vehicle: Vehicle = Vehicle.CAR,
        depart_at: datetime | None = None,
    ) -> CalculatedRoute:
        board = await self.conditions()
        route = board.network.route(
            origin,
            destination,
            vehicle=vehicle,
            mode=mode,
            frame=frame,
            evidence=self.active_evidence(),
            conditions=board,
            depart_at=depart_at,
        )
        self._remember(route)
        return route

    async def _replan(
        self, here: RoutePoint, current: CalculatedRoute, now: datetime
    ) -> CalculatedRoute:
        """New route from where the traveller is now, under the same rules as planning."""
        route = await self.plan(
            here, current.destination, current.mode, current.frame, current.vehicle, now
        )
        route.explanation.append(
            RouteExplanation(
                type="DYNAMIC_REROUTE",
                message="Planned again from your current position after a road update.",
                source="Civix routing",
            )
        )
        return route

    async def compare(
        self,
        origin: RoutePoint,
        destination: RoutePoint,
        frame: str = "NOW",
        vehicle: Vehicle = Vehicle.CAR,
    ) -> tuple[CalculatedRoute, CalculatedRoute, dict[str, float | int]]:
        fastest = await self.plan(origin, destination, RoutingMode.FASTEST, frame, vehicle)
        safest = await self.plan(origin, destination, RoutingMode.SAFEST, frame, vehicle)
        fastest_segments = {edge.physical_segment_id for edge in fastest.edges}
        safest_segments = {edge.physical_segment_id for edge in safest.edges}
        avoided = fastest_segments - safest_segments
        high_risk_avoided = [
            edge
            for edge in fastest.edges
            if edge.physical_segment_id in avoided and edge.flood_risk.get(frame, 0) >= 0.55
        ]
        if high_risk_avoided:
            for edge in high_risk_avoided:
                safest.explanation.append(
                    RouteExplanation(
                        type="FLOOD_RISK_AVOIDED",
                        message=f"Avoids modelled elevated risk on {edge.name or 'Unnamed road'}.",
                        segment_id=edge.physical_segment_id,
                        segment_name=edge.name,
                        source="MODELLED_DEMO",
                        risk_level="HIGH" if edge.flood_risk.get(frame, 0) < 0.75 else "CRITICAL",
                    )
                )
        fastest_risk = fastest.risk_score or 0.0
        risk_reduction = max(0.0, fastest_risk - (safest.risk_score or 0.0))
        metrics: dict[str, float | int] = {
            "additional_distance_m": safest.distance_m - fastest.distance_m,
            "additional_duration_seconds": safest.duration_seconds - fastest.duration_seconds,
            "risk_reduction": risk_reduction,
            "risk_reduction_percent": (risk_reduction / fastest_risk * 100)
            if fastest_risk
            else 0.0,
            "hazardous_segments_avoided": len(high_risk_avoided),
            "closures_avoided": 0,
        }
        return fastest, safest, metrics

    def submit_evidence(
        self,
        *,
        segment_id: str,
        condition: RoadCondition,
        source_type: RoadEvidenceSource,
        confidence: float | None,
        notes: str | None,
        media_reference: str | None,
    ) -> EvidenceRecord:
        """Accept browser evidence as pending; verification is never client-controlled."""
        now = datetime.now(tz=UTC)
        record = EvidenceRecord(
            id=str(uuid.uuid4()),
            source_type=source_type,
            physical_segment_id=segment_id,
            condition=condition,
            confidence=confidence,
            status=EvidenceStatus.PENDING,
            observed_at=now,
            expires_at=now + timedelta(minutes=settings.routing_default_evidence_ttl_minutes),
            provenance={"submitted_via": "Civix API", "verification_control": "server"},
            notes=notes,
            media_reference=media_reference,
        )
        self.evidence[record.id] = record
        return record

    def activate_demo_scenario(self, scenario: str) -> EvidenceRecord | None:
        now = datetime.now(tz=UTC)
        if scenario == "ROAD_REOPENED":
            for record in self.evidence.values():
                if record.physical_segment_id == "balkhu-bridge":
                    record.status = EvidenceStatus.EXPIRED
            return None
        condition = (
            RoadCondition.IMPASSABLE if scenario == "BALKHU_CLOSURE" else RoadCondition.DANGEROUS
        )
        segment = "balkhu-bridge" if scenario == "BALKHU_CLOSURE" else "teku-thapathali"
        record = EvidenceRecord(
            id=str(uuid.uuid4()),
            source_type=RoadEvidenceSource.SIMULATED,
            physical_segment_id=segment,
            condition=condition,
            confidence=None,
            status=EvidenceStatus.VERIFIED,
            observed_at=now,
            expires_at=now + timedelta(hours=2),
            provenance={"source": "SIMULATED_DEMO", "scenario": scenario, "not_live": True},
            notes="Deterministic Phase 2 demonstration evidence.",
        )
        self.evidence[record.id] = record
        return record

    async def reroute(self, route_id: str) -> tuple[CalculatedRoute, bool, str]:
        """One-off check of a stored route; the live trip checker makes the decision."""
        trip = await self.live.open(self.routes[route_id])
        trip.kept.clear()  # an explicit check always reports the current state
        trip.proposal = None
        await self.live.check(trip, force=True)
        proposal = trip.proposal
        if proposal is not None and proposal.route is not None:
            return proposal.route, True, proposal.message
        if trip.state == "NO_ROUTE" and proposal is not None:
            details = (
                {"retry_after": proposal.retry_after.isoformat()} if proposal.retry_after else {}
            )
            raise RoutingError("NO_SAFE_ROUTE", proposal.message, details)
        return trip.route, False, "Current route is unaffected by the latest road updates."

    async def run_live_checks(self) -> None:
        """Background loop: reload updates and re-check open trips regularly."""
        while True:
            await asyncio.sleep(settings.live_trip_check_seconds)
            try:
                if self.updates is not None:
                    await self.updates.ensure_fresh()
                await self.live.check_all()
            except Exception:
                logger.exception("Periodic live trip check failed")


def default_trip_store() -> TripStore:
    """Redis for the real app. ``TRIP_STORE=memory`` is for tests and local tools only."""
    idle = settings.live_trip_idle_minutes * 60
    if settings.trip_store == "memory":
        return InMemoryTripStore(idle)
    return RedisTripStore.from_url(settings.redis_url, idle)


def build_demo_service() -> RoutingService:
    nodes, edges = build_demo_topology()
    info = NetworkInfo(
        source="SIMULATED_DEMO",
        attribution="Demo topology at real place coordinates; not an OSM extract.",
    )
    return RoutingService(
        InMemoryRoutingEngine(nodes, edges, info), trip_store=default_trip_store()
    )


def build_live_service() -> RoutingService:
    from app.infrastructure.database import get_session_factory
    from app.routing.loader import latest_import_version, load_network

    async def latest() -> str | None:
        async with get_session_factory()() as session:
            found = await latest_import_version(session)
        return None if found is None else found[0]

    async def load() -> RoadNetwork | None:
        from app.routing import network_cache

        version = await latest()
        if version is not None:
            cached = await asyncio.to_thread(network_cache.read, version)
            if cached is not None:
                return cached
        async with get_session_factory()() as session:
            network = await load_network(session)
        if network is not None:
            await asyncio.to_thread(network_cache.write, network)
        return network

    from app.roadevidence.risk_table import FileRiskSource, SqlRiskSource
    from app.roadevidence.rule_store import RuleCache
    from app.roadevidence.store import RoadEvidenceBoard, SqlClearances, SqlRepository

    def session() -> Any:
        return get_session_factory()()

    updates = RoadUpdateStore.for_database()
    risk = (
        FileRiskSource(settings.road_risk_table_file)
        if settings.road_risk_table_file
        else SqlRiskSource(session)
    )
    board = RoadEvidenceBoard(
        SqlRepository(session),
        risk=risk,
        officials=updates.effects,
        clearances=SqlClearances(session),
        rules=RuleCache(session).params,
    )
    service = RoutingService(
        provider=LiveNetworkProvider(load, latest),
        updates=updates,
        evidence_board=board,
        trip_store=default_trip_store(),
    )
    from app.roadevidence.rain import SqlRainSource

    board.rain = SqlRainSource(session, stretch_locator(service))
    if isinstance(risk, FileRiskSource):
        risk.ways = NetworkWayIndex(service)
    return service


class NetworkWayIndex:
    """OSM ways behind each routing stretch on the service's current map (and back)."""

    def __init__(self, service: RoutingService) -> None:
        self.service = service
        self._key: int | None = None
        self._ways: dict[str, tuple[int, ...]] = {}
        self._stretches: dict[int, list[str]] = {}

    async def _index(self) -> None:
        try:
            network = await self.service.network()
        except RoutingError:
            self._key, self._ways, self._stretches = None, {}, {}
            return
        if self._key == id(network):
            return
        ways: dict[str, set[int]] = {}
        for edge in network.edges:
            ways.setdefault(edge.physical_segment_id, set()).update(edge.osm_way_ids)
        back: dict[int, list[str]] = {}
        for stretch, ids in ways.items():
            for way in ids:
                back.setdefault(way, []).append(stretch)
        self._ways = {k: tuple(sorted(v)) for k, v in ways.items()}
        self._stretches, self._key = back, id(network)

    async def ways(self, stretch_id: str) -> tuple[int, ...]:
        await self._index()
        return self._ways.get(stretch_id, ())

    async def stretches(self, way_id: int) -> list[str]:
        await self._index()
        return self._stretches.get(way_id, [])


def stretch_locator(
    service: RoutingService,
) -> Callable[[str], Awaitable[tuple[float, float] | None]]:
    """(lat, lon) of the middle of a stretch on the service's current map, or None."""

    async def locate(stretch_id: str) -> tuple[float, float] | None:
        try:
            network = await service.network()
        except RoutingError:
            return None
        index = network.stretch_index.get(stretch_id)
        if index is None:
            return None
        coords = network.stretches[index].coords
        lon, lat = coords[len(coords) // 2]
        return (lat, lon)

    return locate


_service: RoutingService | None = None


def get_routing_service() -> RoutingService:
    """Process-wide routing service; demo only when ``routing_demo_mode`` is on."""
    global _service
    if _service is None:
        _service = build_demo_service() if settings.routing_demo_mode else build_live_service()
    return _service


def reset_routing_service() -> None:
    """Forget the cached service (tests, or after changing demo mode)."""
    global _service
    _service = None
