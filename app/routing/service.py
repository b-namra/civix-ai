"""Application orchestration for planning, comparison and impact-aware rerouting."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from functools import lru_cache

from app.domain.enums import EvidenceStatus, RoadCondition, RoadEvidenceSource, RoutingMode
from app.infrastructure.config import settings
from app.routing.demo import build_demo_topology
from app.routing.engine import InMemoryRoutingEngine, RoutingEngine
from app.routing.types import CalculatedRoute, EvidenceRecord, RouteExplanation, RoutePoint


class RoutingService:
    """Stateful demo adapter whose engine boundary remains production-replaceable."""

    def __init__(self, engine: RoutingEngine) -> None:
        self.engine = engine
        self.routes: dict[str, CalculatedRoute] = {}
        self.evidence: dict[str, EvidenceRecord] = {}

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

    async def plan(
        self, origin: RoutePoint, destination: RoutePoint, mode: RoutingMode, frame: str = "NOW"
    ) -> CalculatedRoute:
        route = await self.engine.calculate_route(
            origin, destination, mode=mode, frame=frame, evidence=self.active_evidence()
        )
        self.routes[route.id] = route
        return route

    async def compare(
        self, origin: RoutePoint, destination: RoutePoint, frame: str = "NOW"
    ) -> tuple[CalculatedRoute, CalculatedRoute, dict[str, float | int]]:
        fastest = await self.plan(origin, destination, RoutingMode.FASTEST, frame)
        safest = await self.plan(origin, destination, RoutingMode.SAFEST, frame)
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
        risk_reduction = max(0.0, fastest.risk_score - safest.risk_score)
        metrics: dict[str, float | int] = {
            "additional_distance_m": safest.distance_m - fastest.distance_m,
            "additional_duration_seconds": safest.duration_seconds - fastest.duration_seconds,
            "risk_reduction": risk_reduction,
            "risk_reduction_percent": (risk_reduction / fastest.risk_score * 100)
            if fastest.risk_score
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
        current = self.routes[route_id]
        active_segments = {
            record.physical_segment_id
            for record in self.active_evidence()
            if record.status == EvidenceStatus.VERIFIED
        }
        route_segments = {edge.physical_segment_id for edge in current.edges}
        affected = bool(active_segments & route_segments)
        if not affected:
            return current, False, "Current route is unaffected by the latest evidence."
        replacement = await self.plan(
            current.origin, current.destination, RoutingMode.SAFEST, current.frame
        )
        replacement.explanation.append(
            RouteExplanation(
                type="DYNAMIC_REROUTE",
                message=(
                    "Route updated because verified road-condition evidence affects the "
                    "active path."
                ),
                source="Civix routing impact service",
            )
        )
        return replacement, True, "Route updated — flooding or a road closure was reported ahead."


@lru_cache
def get_routing_service() -> RoutingService:
    nodes, edges = build_demo_topology()
    return RoutingService(InMemoryRoutingEngine(nodes, edges))
