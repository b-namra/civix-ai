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
    SINKHOLE = "SINKHOLE"
    #: Uncollected or overflowing household waste (``ReportCategory.GARBAGE``).
    GARBAGE = "GARBAGE"
    ILLEGAL_DUMPING = "ILLEGAL_DUMPING"
    WATERLOGGING = "WATERLOGGING"
    ROAD_OBSTRUCTION = "ROAD_OBSTRUCTION"
    FALLEN_TREE = "FALLEN_TREE"
    LANDSLIDE = "LANDSLIDE"
    FLOOD = "FLOOD"
    CONSTRUCTION_DISRUPTION = "CONSTRUCTION_DISRUPTION"
    INFRASTRUCTURE_DAMAGE = "INFRASTRUCTURE_DAMAGE"
    UTILITY_DISRUPTION = "UTILITY_DISRUPTION"
    OTHER = "OTHER"

    @classmethod
    def values(cls) -> list[str]:
        return [member.value for member in cls]


class ReportCategory(StrEnum):
    """The six categories a citizen picks from and the photo classifier predicts.

    The order is the photo classifier's class order (photo AI contract 2.0). Every
    ``IncidentCategory`` maps to one of these (``app/domain/report_categories.py``),
    so older, finer-grained records stay readable and keep their own category.
    """

    ROAD_DAMAGE = "road_damage"
    GARBAGE = "garbage"
    ILLEGAL_DUMPING = "illegal_dumping"
    WATERLOGGING = "waterlogging"
    #: Anything in the way: fallen trees, construction material, debris.
    OBSTRUCTION = "obstruction"
    OTHER = "other"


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


class UserRole(StrEnum):
    CITIZEN = "CITIZEN"
    MUNICIPAL_VIEWER = "MUNICIPAL_VIEWER"
    MUNICIPAL_REVIEWER = "MUNICIPAL_REVIEWER"
    MUNICIPAL_OPERATOR = "MUNICIPAL_OPERATOR"
    MUNICIPAL_SUPERVISOR = "MUNICIPAL_SUPERVISOR"
    SYSTEM_ADMIN = "SYSTEM_ADMIN"


class ObservationVerificationState(StrEnum):
    UNREVIEWED = "UNREVIEWED"
    VALID = "VALID"
    INVALID = "INVALID"
    DUPLICATE = "DUPLICATE"


class PublicVisibilityState(StrEnum):
    PRIVATE_REVIEW = "PRIVATE_REVIEW"
    COMMUNITY_REPORTED = "COMMUNITY_REPORTED"
    AI_PROVISIONAL = "AI_PROVISIONAL"
    VERIFIED_PUBLIC = "VERIFIED_PUBLIC"
    PUBLIC_ALERT = "PUBLIC_ALERT"
    SUPPRESSED = "SUPPRESSED"
    RESOLVED_PUBLIC = "RESOLVED_PUBLIC"


class PublicVerificationState(StrEnum):
    UNVERIFIED = "UNVERIFIED"
    PROVISIONAL = "PROVISIONAL"
    HUMAN_VERIFIED = "HUMAN_VERIFIED"
    RESOLUTION_PENDING = "RESOLUTION_PENDING"
    RESOLUTION_VERIFIED = "RESOLUTION_VERIFIED"


class ReviewDecision(StrEnum):
    CONFIRMED = "CONFIRMED"
    CORRECTED = "CORRECTED"
    REJECTED = "REJECTED"
    NEEDS_EVIDENCE = "NEEDS_EVIDENCE"


class ReviewRequirement(StrEnum):
    NONE = "NONE"
    VISIBILITY_REVIEW = "VISIBILITY_REVIEW"
    HUMAN_VERIFICATION = "HUMAN_VERIFICATION"
    SUPERVISOR_APPROVAL = "SUPERVISOR_APPROVAL"


class ApprovalState(StrEnum):
    DRAFT = "DRAFT"
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    PUBLISHED = "PUBLISHED"
    EXPIRED = "EXPIRED"


class RoadOperationalState(StrEnum):
    NORMAL = "NORMAL"
    CAUTION = "CAUTION"
    DISRUPTED = "DISRUPTED"
    CLOSED = "CLOSED"
    UNKNOWN = "UNKNOWN"


class FusionDecision(StrEnum):
    SAME_INCIDENT = "SAME_INCIDENT"
    POSSIBLE_MATCH = "POSSIBLE_MATCH"
    NEW_INCIDENT = "NEW_INCIDENT"


class EvidenceKind(StrEnum):
    AI_INFERENCE = "AI_INFERENCE"
    HUMAN_LABEL = "HUMAN_LABEL"
    SENSOR_OBSERVATION = "SENSOR_OBSERVATION"
    FORECAST = "FORECAST"
    OFFICIAL_OBSERVATION = "OFFICIAL_OBSERVATION"


class HeatmapType(StrEnum):
    OVERALL_CIVIC_PRESSURE = "OVERALL_CIVIC_PRESSURE"
    ROAD_CONDITION = "ROAD_CONDITION"
    WATERLOGGING = "WATERLOGGING"
    FLOOD = "FLOOD"
    RAIN_INTENSITY = "RAIN_INTENSITY"
    WASTE = "WASTE"
    INFRASTRUCTURE = "INFRASTRUCTURE"
    PRIORITY = "PRIORITY"
    INCIDENT_DENSITY = "INCIDENT_DENSITY"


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


class Vehicle(StrEnum):
    """How the traveller moves; each has its own road access and speeds."""

    CAR = "CAR"
    MOTORCYCLE = "MOTORCYCLE"
    FOOT = "FOOT"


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


class RoadUpdateKind(StrEnum):
    """What an official road update does to the selected stretches."""

    CLOSED = "CLOSED"  # nobody passes
    VEHICLE_RESTRICTION = "VEHICLE_RESTRICTION"  # only the listed vehicles pass
    ONE_WAY = "ONE_WAY"  # only the selected direction stays open
    SLOW = "SLOW"  # passable, but slower or difficult


class RoadUpdateCause(StrEnum):
    CONSTRUCTION = "CONSTRUCTION"
    WATERLOGGING = "WATERLOGGING"
    FLOOD = "FLOOD"
    FALLEN_TREE = "FALLEN_TREE"
    ACCIDENT = "ACCIDENT"
    LANDSLIDE = "LANDSLIDE"
    EVENT = "EVENT"
    OTHER = "OTHER"


class RoadUpdateDirection(StrEnum):
    """Direction relative to the stretch's stored geometry (first point to last)."""

    BOTH = "BOTH"
    FORWARD = "FORWARD"
    BACKWARD = "BACKWARD"


class RoadUpdateStatus(StrEnum):
    """Derived from the update's times; never stored."""

    PLANNED = "PLANNED"
    ACTIVE = "ACTIVE"
    ENDED = "ENDED"


class RoadUpdateAction(StrEnum):
    CREATED = "CREATED"
    EDITED = "EDITED"
    ENDED_EARLY = "ENDED_EARLY"
    EXTENDED = "EXTENDED"
