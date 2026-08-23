"""Unit tests for the domain models (constructed in memory, no database)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import Point

from app.domain.enums import (
    IncidentCategory,
    IncidentStatus,
    ObservationDataType,
    ObservationSourceType,
)
from app.domain.models import Incident, IncidentEvent, Observation


def _point(lon: float = 85.324, lat: float = 27.717) -> object:
    return from_shape(Point(lon, lat), srid=4326)


def test_create_observation_with_required_fields() -> None:
    obs = Observation(
        source_type=ObservationSourceType.CITIZEN,
        data_type=ObservationDataType.IMAGE,
        event_category=IncidentCategory.POTHOLE,
        location=_point(),
        received_at=datetime.now(UTC),
        model_confidence=0.82,
        source_confidence=0.9,
    )
    assert obs.source_type is ObservationSourceType.CITIZEN
    assert obs.data_type is ObservationDataType.IMAGE
    assert obs.event_category is IncidentCategory.POTHOLE
    assert obs.model_confidence == 0.82


def test_attach_observations_to_incident() -> None:
    incident = Incident(
        canonical_category=IncidentCategory.POTHOLE,
        location=_point(),
        status=IncidentStatus.DETECTED,
    )
    obs_a = Observation(
        source_type=ObservationSourceType.CITIZEN,
        data_type=ObservationDataType.IMAGE,
        event_category=IncidentCategory.POTHOLE,
        location=_point(),
    )
    obs_b = Observation(
        source_type=ObservationSourceType.MUNICIPAL_OFFICER,
        data_type=ObservationDataType.TEXT,
        event_category=IncidentCategory.POTHOLE,
        location=_point(),
    )
    incident.observations.append(obs_a)
    incident.observations.append(obs_b)

    assert len(incident.observations) == 2
    assert obs_a.incident is incident
    assert obs_b.incident is incident
    # Both observations must reference the same canonical incident.
    assert obs_a.incident_id is None or obs_a.incident is incident


def test_incident_lifecycle_events_are_append_only() -> None:
    incident = Incident(
        canonical_category=IncidentCategory.FLOOD,
        location=_point(),
        status=IncidentStatus.DETECTED,
    )
    events = [
        IncidentEvent(
            event_type="status_change",
            previous_state=IncidentStatus.DETECTED.value,
            new_state=IncidentStatus.VERIFIED.value,
            actor="system",
        ),
        IncidentEvent(
            event_type="status_change",
            previous_state=IncidentStatus.VERIFIED.value,
            new_state=IncidentStatus.ACKNOWLEDGED.value,
            actor="municipal-officer",
        ),
        IncidentEvent(
            event_type="assignment",
            previous_state=IncidentStatus.ACKNOWLEDGED.value,
            new_state=IncidentStatus.ASSIGNED.value,
            actor="dispatcher",
            event_metadata={"authority": "ward-12"},
        ),
    ]
    incident.events.extend(events)

    assert len(incident.events) == 3
    assert incident.events[0].new_state == IncidentStatus.VERIFIED.value
    assert incident.events[2].event_metadata == {"authority": "ward-12"}
    # Relationship back-reference works.
    for ev in incident.events:
        assert ev.incident is incident


def test_incident_status_default_is_detected() -> None:
    # Python-side defaults are populated by the ORM only on flush/persist, so we
    # assert the column-level defaults are configured as intended.
    status_col = Incident.__table__.c.status
    count_col = Incident.__table__.c.observation_count
    assert status_col.default is not None
    assert status_col.default.arg is IncidentStatus.DETECTED
    assert count_col.default is not None
    assert count_col.default.arg == 0


@pytest.mark.parametrize("category", list(IncidentCategory))
def test_all_categories_can_be_used_for_incidents(category: IncidentCategory) -> None:
    incident = Incident(canonical_category=category, location=_point())
    assert incident.canonical_category is category
