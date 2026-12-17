"""Saved citizen report to incident, against real PostGIS.

Every test uses its own municipality, so fusion never sees another test's data.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.core_models import (
    AIAnalysis,
    DomainEvent,
    IncidentObservation,
    MediaAsset,
    Municipality,
    User,
)
from app.domain.enums import FusionDecision, IncidentCategory, PublicVisibilityState, UserRole
from app.domain.gis_models import RoadSegment
from app.domain.models import Incident, IncidentEvent, Observation
from app.infrastructure.database import get_db
from app.security.auth import get_principal
from app.security.rbac import Principal
from app.services import report_pipeline
from app.services.outbox import EventOutcome, process_next_event

#: Degrees of latitude per metre.
METRE = 1 / 111_195


class City:
    """One isolated municipality with a citizen who submits through the API."""

    def __init__(self, client: Any, factory: async_sessionmaker[AsyncSession], mid: uuid.UUID):
        self.client = client
        self.factory = factory
        self.municipality_id = mid

    async def submit(
        self,
        metres_north: float = 0,
        category: str | None = "POTHOLE",
        media: list[str] | None = None,
    ) -> tuple[uuid.UUID, uuid.UUID]:
        """POST a report and return ``(observation_id, event_id)``."""
        response = await self.client.post(
            "/api/v1/observations",
            json={
                "category_suggested": category,
                "latitude": 27.717 + metres_north * METRE,
                "longitude": 85.324,
                "observed_at": datetime.now(UTC).isoformat(),
                "description": "test report",
                "media_asset_ids": media or [],
            },
        )
        assert response.status_code == 202, response.text
        observation_id = uuid.UUID(response.json()["observation_id"])
        async with self.factory() as session:
            event_id = await session.scalar(
                select(DomainEvent.id).where(DomainEvent.aggregate_id == observation_id)
            )
        return observation_id, event_id

    async def process(self, event_id: uuid.UUID) -> EventOutcome | None:
        return await process_next_event(self.factory, event_id=event_id)

    async def report(self, metres_north: float = 0, category: str | None = "POTHOLE") -> None:
        _, event_id = await self.submit(metres_north, category)
        assert await self.process(event_id) is EventOutcome.PROCESSED

    async def rows(self, model: Any, *where: Any) -> list[Any]:
        async with self.factory() as session:
            return list((await session.execute(select(model).where(*where))).scalars().all())

    async def incidents(self) -> list[Incident]:
        return await self.rows(Incident, Incident.municipality_id == self.municipality_id)

    async def links(self) -> list[IncidentObservation]:
        ids = [incident.id for incident in await self.incidents()]
        return await self.rows(IncidentObservation, IncidentObservation.incident_id.in_(ids))


@pytest_asyncio.fixture
async def city(db_engine: Any) -> AsyncGenerator[City, None]:
    import httpx

    from app.api.main import app

    factory = async_sessionmaker(db_engine, expire_on_commit=False, autoflush=False)
    municipality_id, user_id = uuid.uuid4(), uuid.uuid4()
    async with factory() as session, session.begin():
        session.add(Municipality(id=municipality_id, code=municipality_id.hex, name="Test"))
        await session.flush()
        session.add(
            User(
                id=user_id,
                external_subject=user_id.hex,
                municipality_id=municipality_id,
                role=UserRole.CITIZEN,
            )
        )

    async def _db() -> AsyncGenerator[AsyncSession, None]:
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_principal] = lambda: Principal(
        user_id=user_id, role=UserRole.CITIZEN, municipality_id=municipality_id
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield City(client, factory, municipality_id)
    app.dependency_overrides.clear()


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
    await city.report()
    await city.report(metres_north=12)

    [incident] = await city.incidents()
    assert incident.observation_count == 2
    second = next(link for link in await city.links() if link.fusion_score is not None)
    assert second.fusion_decision is FusionDecision.SAME_INCIDENT
    assert second.fusion_score >= 0.78
    assert second.explanation["reasons"] == ["same_category_close_in_space_and_time"]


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
    events = [(await city.submit(metres_north=metres))[1] for metres in (0, 8)]

    outcomes = await asyncio.gather(*(city.process(event_id) for event_id in events))

    assert outcomes == [EventOutcome.PROCESSED, EventOutcome.PROCESSED]
    [incident] = await city.incidents()
    assert incident.observation_count == 2


async def test_failure_is_recorded_and_retried(city: City, monkeypatch: pytest.MonkeyPatch) -> None:
    await city.report()
    observation_id, event_id = await city.submit(metres_north=10)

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
    road = RoadSegment(
        id=uuid.uuid4(),
        osm_id=f"test-{uuid.uuid4().hex}",
        road_class="primary",
        # Far north of every other test's reports.
        geometry=f"SRID=4326;LINESTRING(85.3239 {27.717 + 5000 * METRE}, "
        f"85.3241 {27.717 + 5000 * METRE})",
    )
    async with city.factory() as session, session.begin():
        session.add(road)
    try:
        await city.report(metres_north=5005)
        [incident] = await city.incidents()
        assert incident.road_segment_id == road.id
    finally:
        async with city.factory() as session, session.begin():
            await session.delete(await session.get(RoadSegment, road.id))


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
