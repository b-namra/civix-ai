"""Explicit domain-event workflow plans and transactional outbox helpers."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.core_models import DomainEvent


@dataclass(frozen=True)
class WorkflowStep:
    name: str
    queue: str
    requires_human: bool = False


WORKFLOW_PLANS: dict[str, tuple[WorkflowStep, ...]] = {
    "observation.received": (
        WorkflowStep("validate_media", "media"),
        WorkflowStep("privacy_process", "media"),
        WorkflowStep("ai_inference", "ai"),
        WorkflowStep("normalize_observation", "core"),
        WorkflowStep("find_fusion_candidates", "fusion"),
        WorkflowStep("fuse_or_create_incident", "fusion"),
        WorkflowStep("gis_enrichment", "gis"),
        WorkflowStep("environmental_enrichment", "providers"),
        WorkflowStep("recompute_scores", "scoring"),
        WorkflowStep("evaluate_review_policy", "review"),
        WorkflowStep("update_urban_state", "state"),
    ),
    "incident.critical_candidate": (
        WorkflowStep("escalate_municipality", "review"),
        WorkflowStep("create_review_task", "review", requires_human=True),
        WorkflowStep("request_corroboration", "notifications"),
        WorkflowStep("schedule_sla_timer", "timers"),
    ),
    "incident.verified": (
        WorkflowStep("update_road_and_area_state", "state"),
        WorkflowStep("update_heatmaps", "state"),
        WorkflowStep("match_subscribers", "notifications"),
        WorkflowStep("draft_alert", "notifications"),
    ),
    "road.disruption_verified": (
        WorkflowStep("update_road_graph", "routing"),
        WorkflowStep("generate_alternatives", "routing"),
        WorkflowStep("request_routing_approval", "review", requires_human=True),
    ),
    "incident.resolved": (
        WorkflowStep("publish_resolution_state", "notifications"),
        WorkflowStep("request_resolution_verification", "notifications"),
        WorkflowStep("schedule_resolution_check", "timers"),
    ),
    "incident.staleness_due": (
        WorkflowStep("decay_confidence", "scoring"),
        WorkflowStep("request_reverification", "review"),
        WorkflowStep("refresh_map_prominence", "state"),
    ),
    "provider.refresh_due": (
        WorkflowStep("fetch_provider", "providers"),
        WorkflowStep("normalize_and_persist", "providers"),
        WorkflowStep("update_provider_health", "providers"),
        WorkflowStep("refresh_urban_state_if_material", "state"),
    ),
}


def workflow_for(event_type: str) -> tuple[WorkflowStep, ...]:
    return WORKFLOW_PLANS.get(event_type, ())


async def enqueue_domain_event(
    session: AsyncSession,
    *,
    aggregate_type: str,
    aggregate_id: uuid.UUID,
    event_type: str,
    payload: dict[str, Any],
    delay: timedelta | None = None,
) -> DomainEvent:
    now = datetime.now(UTC)
    event = DomainEvent(
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        event_type=event_type,
        payload=payload,
        occurred_at=now,
        available_at=now + (delay or timedelta()),
    )
    session.add(event)
    await session.flush()
    return event


__all__ = ["WORKFLOW_PLANS", "WorkflowStep", "enqueue_domain_event", "workflow_for"]
