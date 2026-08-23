"""Core domain enumerations for the Civix AI platform.

These enums describe the controlled vocabularies used across the domain,
application, infrastructure and API layers. They are intentionally free of any
provider-specific or transport-specific details so that the core domain remains
stable while external integrations evolve.
"""

from __future__ import annotations

from enum import IntEnum, StrEnum


class IncidentCategory(StrEnum):
    """Canonical taxonomy of civic infrastructure incident categories.

    The canonical categories are derived from raw observation categories but
    are normalized to this closed set so downstream reasoning, scoring and
    routing can operate against a stable vocabulary.
    """

    POTHOLE = "POTHOLE"
    ROAD_DAMAGE = "ROAD_DAMAGE"
    ILLEGAL_DUMPING = "ILLEGAL_DUMPING"
    WATERLOGGING = "WATERLOGGING"
    ROAD_OBSTRUCTION = "ROAD_OBSTRUCTION"
    FALLEN_TREE = "FALLEN_TREE"
    LANDSLIDE = "LANDSLIDE"
    FLOOD = "FLOOD"
    CONSTRUCTION_DISRUPTION = "CONSTRUCTION_DISRUPTION"
    INFRASTRUCTURE_DAMAGE = "INFRASTRUCTURE_DAMAGE"
    OTHER = "OTHER"

    @classmethod
    def values(cls) -> list[str]:
        return [member.value for member in cls]


class ObservationSourceType(StrEnum):
    """The origin of an observation.

    Observations are produced by heterogeneous sources. Grouping them by source
    type allows the provenance system to apply different trust and freshness
    policies per source without leaking provider details into the core model.
    """

    CITIZEN = "CITIZEN"
    MUNICIPAL_OFFICER = "MUNICIPAL_OFFICER"
    CAMERA = "CAMERA"
    SENSOR = "SENSOR"
    GOVERNMENT_API = "GOVERNMENT_API"
    WEATHER_PROVIDER = "WEATHER_PROVIDER"
    HYDROLOGY_PROVIDER = "HYDROLOGY_PROVIDER"
    SYSTEM = "SYSTEM"

    @classmethod
    def values(cls) -> list[str]:
        return [member.value for member in cls]


class ObservationDataType(StrEnum):
    """The physical kind of data carried by an observation."""

    IMAGE = "IMAGE"
    VIDEO = "VIDEO"
    TEXT = "TEXT"
    SENSOR_READING = "SENSOR_READING"
    API_EVENT = "API_EVENT"

    @classmethod
    def values(cls) -> list[str]:
        return [member.value for member in cls]


class IncidentStatus(StrEnum):
    """Append-only lifecycle states of an incident.

    The lifecycle is intentionally linear-ish but allows for REOPENED and
    DISMISSED terminal-ish states. Every transition is recorded in
    :class:`IncidentEvent` so the state machine remains auditable.
    """

    DETECTED = "DETECTED"
    UNVERIFIED = "UNVERIFIED"
    VERIFIED = "VERIFIED"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    ASSIGNED = "ASSIGNED"
    IN_PROGRESS = "IN_PROGRESS"
    RESOLVED = "RESOLVED"
    REOPENED = "REOPENED"
    DISMISSED = "DISMISSED"

    @classmethod
    def values(cls) -> list[str]:
        return [member.value for member in cls]

    @classmethod
    def _transitions(cls) -> dict[IncidentStatus, set[IncidentStatus]]:
        """Return the allowed forward transitions between statuses.

        This is the canonical state machine used both for validation in the
        domain layer and for documentation. REOPENED returns a resolved or
        dismissed incident back into the active pipeline; DISMISSED and RESOLVED
        are terminal from an operational perspective.
        """
        return {
            cls.DETECTED: {cls.UNVERIFIED, cls.VERIFIED, cls.DISMISSED},
            cls.UNVERIFIED: {cls.VERIFIED, cls.DISMISSED},
            cls.VERIFIED: {cls.ACKNOWLEDGED, cls.DISMISSED, cls.REOPENED},
            cls.ACKNOWLEDGED: {cls.ASSIGNED, cls.DISMISSED},
            cls.ASSIGNED: {cls.IN_PROGRESS, cls.DISMISSED, cls.VERIFIED},
            cls.IN_PROGRESS: {cls.RESOLVED, cls.REOPENED, cls.DISMISSED},
            cls.RESOLVED: {cls.REOPENED},
            cls.REOPENED: {cls.VERIFIED, cls.ACKNOWLEDGED, cls.ASSIGNED, cls.IN_PROGRESS},
            cls.DISMISSED: set(),
        }

    def can_transition_to(self, target: IncidentStatus) -> bool:
        return target in self._transitions().get(self, set())


class ConfidenceLevel(IntEnum):
    """Ordinal confidence level with explicit numerical values.

    Stored as an IntEnum so that it can be persisted as an integer column and
    compared (LOW < MEDIUM < HIGH) in scoring logic.
    """

    LOW = 1
    MEDIUM = 2
    HIGH = 3


class RoutingMode(StrEnum):
    """Supported route optimization policies."""

    FASTEST = "FASTEST"
    SAFEST = "SAFEST"


class RoadCondition(StrEnum):
    """Operational road passability classification."""

    PASSABLE = "PASSABLE"
    SHALLOW = "SHALLOW"
    DIFFICULT = "DIFFICULT"
    DANGEROUS = "DANGEROUS"
    IMPASSABLE = "IMPASSABLE"


class EvidenceStatus(StrEnum):
    """Server-controlled road evidence lifecycle."""

    PENDING = "PENDING"
    VERIFIED = "VERIFIED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"


class RoadEvidenceSource(StrEnum):
    """Controlled source classes for road-condition evidence."""

    CITIZEN_REPORT = "CITIZEN_REPORT"
    MUNICIPALITY_REPORT = "MUNICIPALITY_REPORT"
    SENSOR_OBSERVATION = "SENSOR_OBSERVATION"
    CAMERA_OBSERVATION = "CAMERA_OBSERVATION"
    HAZARD_MODEL = "HAZARD_MODEL"
    FLOOD_MODEL = "FLOOD_MODEL"
    EMERGENCY_SERVICE_REPORT = "EMERGENCY_SERVICE_REPORT"
    SIMULATED = "SIMULATED"
