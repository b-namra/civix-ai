"""Integration tests for the API surface (requires a live PostGIS database).

These tests seed data through the shared ``db_session`` fixture and exercise the
HTTP API via ``api_client`` (which overrides the ``get_db`` dependency). They are
skipped automatically when ``DATABASE_URL`` is not configured.
"""

from __future__ import annotations

import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import Point

from app.domain.enums import (
    IncidentCategory,
    IncidentStatus,
    ObservationDataType,
    ObservationSourceType,
)
from app.domain.models import Incident, Observation

pytestmark = pytest.mark.usefixtures("db_session")


def _point(lon: float = 85.324, lat: float = 27.717) -> object:
    return from_shape(Point(lon, lat), srid=4326)


async def test_health_endpoint(api_client: object) -> None:  # type: ignore[valid-type]
    response = await api_client.get("/health")  # type: ignore[attr-defined]
    assert response.status_code == 200
    body = response.json()
    assert body["status"] in {"ok", "degraded"}
    assert body["database"] in {"connected", "unavailable"}


async def test_get_incidents_empty_then_seeded(
    api_client: object,
    db_session: object,  # type: ignore[valid-type]
) -> None:
    client = api_client  # type: ignore[assignment]
    session = db_session  # type: ignore[assignment]

    empty = await client.get("/api/v1/incidents")
    assert empty.status_code == 200
    assert isinstance(empty.json(), list)

    incident = Incident(
        canonical_category=IncidentCategory.POTHOLE,
        location=_point(),
        status=IncidentStatus.UNVERIFIED,
    )
    observation = Observation(
        source_type=ObservationSourceType.CITIZEN,
        data_type=ObservationDataType.IMAGE,
        event_category=IncidentCategory.POTHOLE,
        location=_point(),
        description="Deep pothole on main road",
    )
    incident.observations.append(observation)
    incident.observation_count = 1
    session.add(incident)
    await session.commit()
    await session.refresh(incident)

    listed = await client.get("/api/v1/incidents")
    assert listed.status_code == 200
    payload = listed.json()
    assert any(item["id"] == str(incident.id) for item in payload)

    detail = await client.get(f"/api/v1/incidents/{incident.id}")
    assert detail.status_code == 200
    detail_body = detail.json()
    assert detail_body["canonical_category"] == "POTHOLE"
    assert detail_body["status"] == "UNVERIFIED"
    assert detail_body["location"]["latitude"] == 27.717
    assert len(detail_body["events"]) == 0


async def test_get_incident_not_found(api_client: object) -> None:  # type: ignore[valid-type]
    client = api_client  # type: ignore[assignment]
    response = await client.get("/api/v1/incidents/00000000-0000-0000-0000-000000000000")
    assert response.status_code == 404


async def test_get_observation(
    api_client: object,
    db_session: object,  # type: ignore[valid-type]
) -> None:
    client = api_client  # type: ignore[assignment]
    session = db_session  # type: ignore[assignment]

    incident = Incident(
        canonical_category=IncidentCategory.FLOOD,
        location=_point(),
        status=IncidentStatus.DETECTED,
    )
    observation = Observation(
        source_type=ObservationSourceType.SENSOR,
        data_type=ObservationDataType.SENSOR_READING,
        event_category=IncidentCategory.FLOOD,
        location=_point(),
        model_confidence=0.5,
    )
    incident.observations.append(observation)
    session.add(incident)
    await session.commit()
    await session.refresh(observation)

    response = await client.get(f"/api/v1/observations/{observation.id}")
    assert response.status_code == 200
    body = response.json()
    assert body["id"] == str(observation.id)
    assert body["source_type"] == "SENSOR"
    assert body["data_type"] == "SENSOR_READING"


async def test_get_observation_not_found(api_client: object) -> None:  # type: ignore[valid-type]
    client = api_client  # type: ignore[assignment]
    response = await client.get("/api/v1/observations/00000000-0000-0000-0000-000000000000")
    assert response.status_code == 404


async def test_list_observations(
    api_client: object,
    db_session: object,  # type: ignore[valid-type]
) -> None:
    client = api_client  # type: ignore[assignment]
    session = db_session  # type: ignore[assignment]
    observation = Observation(
        source_type=ObservationSourceType.CAMERA,
        data_type=ObservationDataType.IMAGE,
        event_category=IncidentCategory.ROAD_OBSTRUCTION,
        location=_point(),
        description="Camera signal",
    )
    session.add(observation)
    await session.commit()

    response = await client.get("/api/v1/observations?source_type=CAMERA")
    assert response.status_code == 200
    body = response.json()
    assert any(item["id"] == str(observation.id) for item in body)
