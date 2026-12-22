"""Unit tests for the core domain enumerations."""

from __future__ import annotations

import pytest

from app.domain.enums import (
    ConfidenceLevel,
    IncidentCategory,
    IncidentStatus,
    ObservationDataType,
    ObservationSourceType,
)


def test_incident_category_values_are_stable() -> None:
    expected = {
        "POTHOLE",
        "ROAD_DAMAGE",
        "SINKHOLE",
        "GARBAGE",  # added with the six report categories (migration 0015)
        "ILLEGAL_DUMPING",
        "WATERLOGGING",
        "ROAD_OBSTRUCTION",
        "FALLEN_TREE",
        "LANDSLIDE",
        "FLOOD",
        "CONSTRUCTION_DISRUPTION",
        "INFRASTRUCTURE_DAMAGE",
        "UTILITY_DISRUPTION",
        "OTHER",
    }
    assert set(IncidentCategory.values()) == expected


def test_observation_source_type_values_are_stable() -> None:
    expected = {
        "CITIZEN",
        "MUNICIPAL_OFFICER",
        "CAMERA",
        "SENSOR",
        "GOVERNMENT_API",
        "WEATHER_PROVIDER",
        "HYDROLOGY_PROVIDER",
        "SYSTEM",
    }
    assert set(ObservationSourceType.values()) == expected


def test_observation_data_type_values_are_stable() -> None:
    expected = {"IMAGE", "VIDEO", "TEXT", "SENSOR_READING", "API_EVENT"}
    assert set(ObservationDataType.values()) == expected


def test_confidence_level_is_ordinal_int_enum() -> None:
    assert ConfidenceLevel.LOW == 1
    assert ConfidenceLevel.MEDIUM == 2
    assert ConfidenceLevel.HIGH == 3
    assert ConfidenceLevel.LOW < ConfidenceLevel.MEDIUM < ConfidenceLevel.HIGH


@pytest.mark.parametrize(
    ("current", "target", "allowed"),
    [
        (IncidentStatus.DETECTED, IncidentStatus.UNVERIFIED, True),
        (IncidentStatus.DETECTED, IncidentStatus.VERIFIED, True),
        (IncidentStatus.DETECTED, IncidentStatus.DISMISSED, True),
        (IncidentStatus.DETECTED, IncidentStatus.RESOLVED, False),
        (IncidentStatus.UNVERIFIED, IncidentStatus.VERIFIED, True),
        (IncidentStatus.VERIFIED, IncidentStatus.ACKNOWLEDGED, True),
        (IncidentStatus.ACKNOWLEDGED, IncidentStatus.ASSIGNED, True),
        (IncidentStatus.ASSIGNED, IncidentStatus.IN_PROGRESS, True),
        (IncidentStatus.IN_PROGRESS, IncidentStatus.RESOLVED, True),
        (IncidentStatus.RESOLVED, IncidentStatus.REOPENED, True),
        (IncidentStatus.RESOLVED, IncidentStatus.VERIFIED, False),
        (IncidentStatus.REOPENED, IncidentStatus.IN_PROGRESS, True),
        (IncidentStatus.DISMISSED, IncidentStatus.RESOLVED, False),
    ],
)
def test_incident_status_transitions(
    current: IncidentStatus, target: IncidentStatus, allowed: bool
) -> None:
    assert current.can_transition_to(target) is allowed


def test_terminal_states_have_no_outgoing_transitions() -> None:
    assert IncidentStatus.DISMISSED._transitions()[IncidentStatus.DISMISSED] == set()
    assert IncidentStatus.DISMISSED.can_transition_to(IncidentStatus.RESOLVED) is False
