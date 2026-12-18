"""Shared steps for tests that take an incident through the response lifecycle."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, update

from app.domain.core_models import DomainEvent, MediaAsset, Ward
from app.domain.enums import IncidentStatus, UserRole
from app.domain.models import Incident
from tests.integration.conftest import METRE, City

DUE = (datetime.now(UTC) + timedelta(days=3)).isoformat()


class Response:
    """A city plus the extras the response tests need."""

    def __init__(self, city: City) -> None:
        self.city = city
        self.asset_ids: list[uuid.UUID] = []

    async def asset(self) -> uuid.UUID:
        asset = MediaAsset(
            id=uuid.uuid4(),
            storage_key=f"test/{uuid.uuid4().hex}.jpg",
            mime_type="image/jpeg",
            size_bytes=10,
            integrity_sha256="0" * 64,
        )
        async with self.city.factory() as session, session.begin():
            session.add(asset)
        self.asset_ids.append(asset.id)
        return asset.id

    async def post(self, role: UserRole, path: str, body: dict[str, Any] | None = None) -> Any:
        self.city.act_as(role)
        return await self.city.client.post(f"/api/v1{path}", json=body or {})

    async def new_incident(self, metres_north: float = 0, category: str = "POTHOLE") -> Incident:
        before = {i.id for i in await self.city.incidents()}
        await self.city.report(metres_north, category)
        [incident] = [i for i in await self.city.incidents() if i.id not in before]
        return incident

    async def verified(self, **kwargs: Any) -> Incident:
        incident = await self.new_incident(**kwargs)
        response = await self.post(
            UserRole.MUNICIPAL_REVIEWER,
            f"/incidents/{incident.id}/review",
            {"decision": "CONFIRMED"},
        )
        assert response.status_code == 201, response.text
        return incident

    async def assigned(self, **kwargs: Any) -> Incident:
        incident = await self.verified(**kwargs)
        response = await self.post(
            UserRole.MUNICIPAL_OPERATOR,
            f"/incidents/{incident.id}/assignment",
            {"team": "Ward 5 road crew", "due_at": DUE, "notes": "fix it this week"},
        )
        assert response.status_code == 200, response.text
        return incident

    async def in_progress(self, **kwargs: Any) -> Incident:
        incident = await self.assigned(**kwargs)
        response = await self.post(
            UserRole.MUNICIPAL_OPERATOR, f"/incidents/{incident.id}/start-work"
        )
        assert response.status_code == 200, response.text
        return incident

    async def resolve(self, incident: Incident, **overrides: Any) -> Any:
        body = {
            "resolution_type": "REPAIRED",
            "notes": "filled and levelled",
            "after_photo_media_asset_id": str(await self.asset()),
            **overrides,
        }
        return await self.post(
            UserRole.MUNICIPAL_OPERATOR, f"/incidents/{incident.id}/resolution", body
        )

    async def resolved(self, **kwargs: Any) -> Incident:
        incident = await self.in_progress(**kwargs)
        response = await self.resolve(incident)
        assert response.status_code == 200, response.text
        return incident

    async def ward(
        self, code: str, name: str | None = None, around_north: float = 0, half_m: float = 300
    ) -> uuid.UUID:
        """A square ward ``half_m`` metres each way around the test point. Goes with the city."""
        lat = 27.717 + around_north * METRE
        d_lat, d_lon = half_m * METRE, half_m * METRE / 0.885
        south, north, west, east = lat - d_lat, lat + d_lat, 85.324 - d_lon, 85.324 + d_lon
        ring = f"{west} {south}, {east} {south}, {east} {north}, {west} {north}, {west} {south}"
        ward = Ward(
            id=uuid.uuid4(),
            municipality_id=self.city.municipality_id,
            code=code,
            name=name,
            geometry=f"SRID=4326;MULTIPOLYGON((({ring})))",
        )
        async with self.city.factory() as session, session.begin():
            session.add(ward)
        return ward.id

    async def current(self, incident: Incident) -> Incident:
        [row] = await self.city.rows(Incident, Incident.id == incident.id)
        return row

    async def set_status(self, incident: Incident, status: IncidentStatus, **fields: Any) -> None:
        async with self.city.factory() as session, session.begin():
            await session.execute(
                update(Incident).where(Incident.id == incident.id).values(status=status, **fields)
            )

    async def cleanup(self) -> None:
        """Remove what the city's own cleanup does not know about."""
        ids = [incident.id for incident in await self.city.incidents()]
        async with self.city.factory() as session, session.begin():
            await session.execute(delete(DomainEvent).where(DomainEvent.aggregate_id.in_(ids)))
        await self.city.cleanup()
        async with self.city.factory() as session, session.begin():
            await session.execute(delete(MediaAsset).where(MediaAsset.id.in_(self.asset_ids)))
