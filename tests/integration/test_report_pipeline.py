"""Saved citizen report to incident, against real PostGIS.

Every test uses its own municipality, so fusion never sees another test's data.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.core_models import AIAnalysis, DomainEvent, MediaAsset
from app.domain.enums import FusionDecision, IncidentCategory, PublicVisibilityState
from app.domain.models import IncidentEvent, Observation
from app.services import report_pipeline
from app.services.outbox import EventOutcome
from tests.integration.conftest import City


async def test_one_report_creates_one_private_incident(city: City) -> None:
    await city.report()

    [incident] = await city.incidents()
    assert incident.observation_count == 1
    assert incident.public_visibility_status is PublicVisibilityState.PRIVATE_REVIEW
    # Nothing is invented for inputs that do not exist yet.
    assert incident.severity_score is None
    assert incident.confidence is None
    assert incident.priority_score is None
    [link] = await city.links()
    assert link.fusion_decision is FusionDecision.NEW_INCIDENT
    assert link.explanation["photo_analysis"]["status"] == "NOT_ANALYSED"
    assert link.explanation["assessment"]["severity"] == "unknown"
    assert await city.rows(AIAnalysis, AIAnalysis.observation_id == link.observation_id) == []


async def test_two_reports_of_same_problem_become_one_incident(city: City) -> None:
    await city.report(category="WATERLOGGING")
    await city.report(metres_north=30, category="WATERLOGGING")

    [incident] = await city.incidents()
    assert incident.observation_count == 2
    second = next(link for link in await city.links() if link.fusion_score is not None)
    assert second.fusion_decision is FusionDecision.SAME_INCIDENT
    assert second.fusion_score >= 0.78
    assert second.explanation["signal_count"] == 3
    assert second.explanation["reasons"] == ["same_category_close_in_space_and_time"]


async def test_pothole_reports_merge_only_with_a_matching_road(city: City) -> None:
    await city.report()
    await city.report(metres_north=3)
    assert len(await city.incidents()) == 2  # nothing corroborates: a person decides


async def test_pothole_reports_on_the_same_road_merge(city: City) -> None:
    await city.add_road()
    await city.report()
    await city.report(metres_north=3)

    [incident] = await city.incidents()
    assert incident.observation_count == 2


async def test_two_different_problems_close_together_stay_separate(city: City) -> None:
    await city.report(category="POTHOLE")
    await city.report(metres_north=5, category="ILLEGAL_DUMPING")

    incidents = await city.incidents()
    assert {item.canonical_category for item in incidents} == {
        IncidentCategory.POTHOLE,
        IncidentCategory.ILLEGAL_DUMPING,
    }
    assert all(item.operational_status is None for item in incidents)


async def test_uncertain_match_goes_to_review_and_is_not_merged(city: City) -> None:
    await city.report()
    await city.report(metres_north=100)

    incidents = await city.incidents()
    assert len(incidents) == 2
    [flagged] = [i for i in incidents if i.operational_status == report_pipeline.MERGE_REVIEW]
    [event] = await city.rows(IncidentEvent, IncidentEvent.incident_id == flagged.id)
    assert event.event_type == "merge_review_required"
    assert event.event_metadata["candidates"][0]["decision"] == "POSSIBLE_MATCH"


async def test_running_same_event_twice_changes_nothing(city: City) -> None:
    observation_id, event_id = await city.submit()
    assert await city.process(event_id) is EventOutcome.PROCESSED
    [before] = await city.incidents()

    assert await city.process(event_id) is None
    # Even a redelivery that lost the processed mark must not duplicate anything.
    async with city.factory() as session, session.begin():
        event = await session.get(DomainEvent, event_id)
        event.processed_at = None
    assert await city.process(event_id) is EventOutcome.PROCESSED

    [after] = await city.incidents()
    assert (after.observation_count, after.updated_at) == (1, before.updated_at)
    assert len(await city.links()) == 1
    assert len(await city.rows(IncidentEvent, IncidentEvent.incident_id == after.id)) == 1


async def test_two_workers_cannot_process_the_same_event(
    city: City, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, event_id = await city.submit()
    claimed, release = asyncio.Event(), asyncio.Event()

    async def slow(session: AsyncSession, observation_id: uuid.UUID, **kwargs: Any) -> uuid.UUID:
        claimed.set()
        await release.wait()
        return await report_pipeline.process_observation(session, observation_id, **kwargs)

    monkeypatch.setattr("app.services.outbox.process_observation", slow)
    first = asyncio.create_task(city.process(event_id))
    try:
        await asyncio.wait_for(claimed.wait(), 10)
        # The row is locked: the second worker skips it without waiting.
        assert await asyncio.wait_for(city.process(event_id), 10) is None
    finally:
        release.set()
    assert await asyncio.wait_for(first, 10) is EventOutcome.PROCESSED
    assert len(await city.incidents()) == 1


async def test_concurrent_reports_of_same_problem_make_one_incident(city: City) -> None:
    events = [(await city.submit(metres_north=metres, category="FLOOD"))[1] for metres in (0, 8)]

    outcomes = await asyncio.gather(*(city.process(event_id) for event_id in events))

    assert outcomes == [EventOutcome.PROCESSED, EventOutcome.PROCESSED]
    [incident] = await city.incidents()
    assert incident.observation_count == 2


async def test_failure_is_recorded_and_retried(city: City, monkeypatch: pytest.MonkeyPatch) -> None:
    await city.report(category="FLOOD")
    observation_id, event_id = await city.submit(metres_north=10, category="FLOOD")

    def broken(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("fusion exploded")

    with monkeypatch.context() as patch:
        patch.setattr(report_pipeline, "evaluate_fusion", broken)
        assert await city.process(event_id) is EventOutcome.FAILED

    [event] = await city.rows(DomainEvent, DomainEvent.id == event_id)
    assert (event.attempts, event.processed_at) == (1, None)
    assert event.last_error == "RuntimeError: fusion exploded"
    assert event.available_at > datetime.now(UTC)
    [observation] = await city.rows(Observation, Observation.id == observation_id)
    assert observation.incident_id is None

    # Not due yet, then due again.
    assert await city.process(event_id) is None
    async with city.factory() as session, session.begin():
        (await session.get(DomainEvent, event_id)).available_at = func.now()
    assert await city.process(event_id) is EventOutcome.PROCESSED

    [event] = await city.rows(DomainEvent, DomainEvent.id == event_id)
    assert (event.attempts, event.last_error) == (2, None)
    [incident] = await city.incidents()
    assert incident.observation_count == 2


async def test_report_is_snapped_to_a_nearby_road(city: City) -> None:
    road_id = await city.add_road()
    await city.report(metres_north=5)

    [incident] = await city.incidents()
    assert incident.road_segment_id == road_id


async def test_report_with_photo_stores_no_ai_result(city: City) -> None:
    media_id = uuid.uuid4()
    async with city.factory() as session, session.begin():
        session.add(
            MediaAsset(
                id=media_id,
                storage_key=f"original/test/{media_id}.jpg",
                mime_type="image/jpeg",
                size_bytes=1,
                integrity_sha256="a" * 64,
            )
        )
    observation_id, event_id = await city.submit(media=[str(media_id)])

    assert await city.process(event_id) is EventOutcome.PROCESSED

    [link] = await city.links()
    assert link.explanation["photo_analysis"] == {
        "status": "NOT_ANALYSED",
        "reason": "no_model_result",
    }
    assert await city.rows(AIAnalysis, AIAnalysis.observation_id == observation_id) == []
