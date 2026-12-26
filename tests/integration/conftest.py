"""Fixtures for tests that drive the report pipeline through the API."""

from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest_asyncio
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.main import app
from app.domain.core_models import (
    AuditLog,
    DomainEvent,
    IncidentObservation,
    MediaAsset,
    Municipality,
    ObservationMedia,
    User,
)
from app.domain.enums import UserRole
from app.domain.gis_models import RoadSegment
from app.domain.models import Incident, Observation
from app.infrastructure.database import get_db
from app.security.auth import get_principal
from app.security.rbac import Principal
from app.services.outbox import EventOutcome, process_next_event

#: Degrees of latitude per metre.
METRE = 1 / 111_195


class City:
    """One isolated municipality with a citizen who submits through the API."""

    def __init__(self, client: Any, factory: async_sessionmaker[AsyncSession], mid: uuid.UUID):
        self.client = client
        self.factory = factory
        self.municipality_id = mid
        self.road_ids: list[uuid.UUID] = []
        self.users = {
            role: uuid.uuid4()
            for role in (
                UserRole.CITIZEN,
                UserRole.MUNICIPAL_OPERATOR,
                UserRole.MUNICIPAL_SUPERVISOR,
                UserRole.MUNICIPAL_REVIEWER,
                UserRole.MUNICIPAL_VIEWER,
            )
        }

    async def cleanup(self) -> None:
        """Delete everything this city created, in foreign-key order."""
        mine = Observation.municipality_id == self.municipality_id
        async with self.factory() as session, session.begin():
            observation_ids = list(await session.scalars(select(Observation.id).where(mine)))
            media_ids = list(
                await session.scalars(
                    select(ObservationMedia.media_asset_id).where(
                        ObservationMedia.observation_id.in_(observation_ids)
                    )
                )
            )
            for statement in (
                delete(Incident).where(Incident.municipality_id == self.municipality_id),
                delete(DomainEvent).where(DomainEvent.aggregate_id.in_(observation_ids)),
                delete(Observation).where(mine),
                delete(MediaAsset).where(MediaAsset.id.in_(media_ids)),
                delete(RoadSegment).where(RoadSegment.id.in_(self.road_ids)),
                delete(AuditLog).where(AuditLog.municipality_id == self.municipality_id),
                delete(User).where(User.municipality_id == self.municipality_id),
                delete(Municipality).where(Municipality.id == self.municipality_id),
            ):
                await session.execute(statement)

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

    async def add_road(self, metres_north: float = 0, length_m: float = 20) -> uuid.UUID:
        """A road running north from this point. Removed after the test."""
        start, end = (27.717 + m * METRE for m in (metres_north - 2, metres_north + length_m))
        road = RoadSegment(
            id=uuid.uuid4(),
            osm_id=f"test-{uuid.uuid4().hex}",
            road_class="primary",
            geometry=f"SRID=4326;LINESTRING(85.324 {start}, 85.324 {end})",
        )
        async with self.factory() as session, session.begin():
            session.add(road)
        self.road_ids.append(road.id)
        return road.id

    def act_as(self, role: UserRole, municipality_id: uuid.UUID | None = None) -> None:
        user_id = self.users[role]
        app.dependency_overrides[get_principal] = lambda: Principal(
            user_id=user_id, role=role, municipality_id=municipality_id or self.municipality_id
        )


@pytest_asyncio.fixture
async def city(db_engine: Any) -> AsyncGenerator[City, None]:
    factory = async_sessionmaker(db_engine, expire_on_commit=False, autoflush=False)
    municipality_id = uuid.uuid4()

    async def _db() -> AsyncGenerator[AsyncSession, None]:
        async with factory() as session:
            yield session

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        city = City(client, factory, municipality_id)
        async with factory() as session, session.begin():
            session.add(Municipality(id=municipality_id, code=municipality_id.hex, name="Test"))
            await session.flush()
            for role, user_id in city.users.items():
                session.add(
                    User(
                        id=user_id,
                        external_subject=user_id.hex,
                        municipality_id=municipality_id,
                        role=role,
                    )
                )
        app.dependency_overrides[get_db] = _db
        city.act_as(UserRole.CITIZEN)
        try:
            yield city
        finally:
            app.dependency_overrides.clear()
            await city.cleanup()


@pytest_asyncio.fixture
async def flow(city: City) -> AsyncGenerator[Any, None]:
    """A city plus helpers that take incidents through review, assignment and resolution."""
    from tests.integration.response_helpers import Response

    helper = Response(city)
    yield helper
    await helper.cleanup()
