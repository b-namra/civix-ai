"""Synthetic demo data for the viva: incidents across the valley and a few blocked roads.

Created only by ``python scripts/seed_deploy.py --demo-data`` and removed by
``--remove-demo-data``. Nothing here is a real report. Every row says so:

- each incident's subtype starts with ``DEMO_LABEL`` ("demo (synthetic)"), which the
  app shows as its name, and its one observation carries
  ``raw_payload = {"demo": true, "synthetic": true}`` and ``provenance.source =
  "SYNTHETIC_DEMO"``;
- the road reports are citizen reports from three demo reporter accounts
  (``demo-reporter-1`` to ``-3``), with ``notes`` starting with ``DEMO_LABEL``.
  Road reports can't be deleted (the table is append-only), so removing the demo
  data leaves them; they stop counting within ``rules.Params.max_age`` (6 h).

The places are real neighbourhoods of the valley at approximate coordinates; the
problems, severities and times are made up from a fixed random seed, so a second
run gives the same incidents. Running it again moves the incidents' times back to
"recent" and files the road reports again, so the road verdicts are fresh: reports
fade within a few hours (``rules.Params.citizen_half_life``), so run it shortly
before showing the app.
"""

from __future__ import annotations

import math
import random
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from geoalchemy2 import WKTElement
from sqlalchemy import delete, select

from app.domain.core_models import IncidentObservation, Municipality, User
from app.domain.enums import (
    FusionDecision,
    IncidentCategory,
    IncidentStatus,
    ObservationDataType,
    ObservationSourceType,
    PublicVerificationState,
    PublicVisibilityState,
    ReportCategory,
    RoadCondition,
    UserRole,
    Vehicle,
)
from app.domain.models import Incident, Observation
from app.domain.report_categories import DEFAULT_INCIDENT
from app.overview.heatmap import Grid
from app.roadevidence.models import RoadEvidenceItem

DEMO_LABEL = "demo (synthetic)"
NAMESPACE = uuid.UUID("6d656d6f-6369-7669-782d-64656d6f0001")
SEED = 20261222

#: (place, municipality code, latitude, longitude), approximate.
HOTSPOTS: list[tuple[str, str, float, float]] = [
    ("Kalanki", "KMC", 27.6935, 85.2817),
    ("Kalimati", "KMC", 27.6985, 85.2990),
    ("Thamel", "KMC", 27.7154, 85.3123),
    ("Balaju", "KMC", 27.7343, 85.3043),
    ("Maharajgunj", "KMC", 27.7369, 85.3304),
    ("Chabahil", "KMC", 27.7172, 85.3466),
    ("New Baneshwor", "KMC", 27.6889, 85.3420),
    ("Koteshwor", "KMC", 27.6789, 85.3496),
    ("Pulchowk", "LMC", 27.6782, 85.3169),
    ("Jawalakhel", "LMC", 27.6727, 85.3141),
    ("Satdobato", "LMC", 27.6588, 85.3250),
    ("Gwarko", "LMC", 27.6667, 85.3326),
    ("Sallaghari", "BMC", 27.6740, 85.4096),
    ("Bhaktapur Durbar Square", "BMC", 27.6721, 85.4281),
]

#: What each hotspot mostly has. Every category appears in several places.
MIX: dict[str, list[ReportCategory]] = {
    "Kalanki": [
        ReportCategory.ROAD_DAMAGE,
        ReportCategory.OBSTRUCTION,
        ReportCategory.WATERLOGGING,
    ],
    "Kalimati": [
        ReportCategory.GARBAGE,
        ReportCategory.ILLEGAL_DUMPING,
        ReportCategory.WATERLOGGING,
    ],
    "Thamel": [ReportCategory.GARBAGE, ReportCategory.OBSTRUCTION, ReportCategory.OTHER],
    "Balaju": [ReportCategory.WATERLOGGING, ReportCategory.ROAD_DAMAGE, ReportCategory.GARBAGE],
    "Maharajgunj": [ReportCategory.ROAD_DAMAGE, ReportCategory.OTHER, ReportCategory.OBSTRUCTION],
    "Chabahil": [
        ReportCategory.ILLEGAL_DUMPING,
        ReportCategory.GARBAGE,
        ReportCategory.ROAD_DAMAGE,
    ],
    "New Baneshwor": [
        ReportCategory.WATERLOGGING,
        ReportCategory.ROAD_DAMAGE,
        ReportCategory.OTHER,
    ],
    "Koteshwor": [
        ReportCategory.OBSTRUCTION,
        ReportCategory.ROAD_DAMAGE,
        ReportCategory.WATERLOGGING,
    ],
    "Pulchowk": [ReportCategory.ROAD_DAMAGE, ReportCategory.GARBAGE, ReportCategory.OTHER],
    "Jawalakhel": [
        ReportCategory.ILLEGAL_DUMPING,
        ReportCategory.OBSTRUCTION,
        ReportCategory.GARBAGE,
    ],
    "Satdobato": [
        ReportCategory.WATERLOGGING,
        ReportCategory.ILLEGAL_DUMPING,
        ReportCategory.ROAD_DAMAGE,
    ],
    "Gwarko": [ReportCategory.OBSTRUCTION, ReportCategory.WATERLOGGING, ReportCategory.OTHER],
    "Sallaghari": [
        ReportCategory.GARBAGE,
        ReportCategory.ROAD_DAMAGE,
        ReportCategory.ILLEGAL_DUMPING,
    ],
    "Bhaktapur Durbar Square": [
        ReportCategory.OTHER,
        ReportCategory.GARBAGE,
        ReportCategory.ROAD_DAMAGE,
    ],
}

#: A finer stored category for some reports, so older categories show too.
FINER: dict[ReportCategory, list[IncidentCategory]] = {
    ReportCategory.ROAD_DAMAGE: [IncidentCategory.POTHOLE, IncidentCategory.ROAD_DAMAGE],
    ReportCategory.OBSTRUCTION: [IncidentCategory.FALLEN_TREE, IncidentCategory.ROAD_OBSTRUCTION],
    ReportCategory.WATERLOGGING: [IncidentCategory.WATERLOGGING, IncidentCategory.FLOOD],
}

#: Severity range by report category (0 to 1), before a little noise.
SEVERITY: dict[ReportCategory, tuple[float, float]] = {
    ReportCategory.ROAD_DAMAGE: (0.40, 0.85),
    ReportCategory.GARBAGE: (0.20, 0.50),
    ReportCategory.ILLEGAL_DUMPING: (0.30, 0.65),
    ReportCategory.WATERLOGGING: (0.45, 0.90),
    ReportCategory.OBSTRUCTION: (0.50, 0.95),
    ReportCategory.OTHER: (0.15, 0.40),
}

#: How many incidents each place has: busier junctions have more, so the heatmap varies.
PER_HOTSPOT: dict[str, int] = {
    "Kalanki": 8,
    "Koteshwor": 7,
    "New Baneshwor": 6,
    "Kalimati": 6,
    "Balaju": 5,
    "Chabahil": 5,
    "Thamel": 5,
    "Satdobato": 4,
    "Pulchowk": 4,
    "Jawalakhel": 4,
    "Gwarko": 3,
    "Maharajgunj": 3,
    "Sallaghari": 3,
    "Bhaktapur Durbar Square": 3,
}
#: Places where three demo reporters say the road is impassable, and where one says
#: it is difficult. The nearest drivable road to each point is used.
BLOCKED_AT: list[tuple[str, float, float]] = [
    ("Kalanki junction", 27.6935, 85.2817),
    ("Koteshwor junction", 27.6789, 85.3496),
    ("Balkhu bridge", 27.6846, 85.2973),
]
CAUTION_AT: list[tuple[str, float, float]] = [
    ("Bagmati corridor, Thapathali", 27.6905, 85.3170),
    ("Balaju bypass", 27.7343, 85.3043),
]
REPORTERS = [(uuid.uuid5(NAMESPACE, f"reporter-{n}"), f"demo-reporter-{n}") for n in (1, 2, 3)]


@dataclass(frozen=True)
class DemoIncident:
    id: uuid.UUID
    observation_id: uuid.UUID
    place: str
    municipality: str
    latitude: float
    longitude: float
    report_category: ReportCategory
    category: IncidentCategory
    severity: float
    confidence: float
    hours_ago: float
    verified: bool


def incidents() -> list[DemoIncident]:
    """The demo incidents: the same list on every run."""
    rng = random.Random(SEED)
    grid = Grid.from_settings()
    found = []
    for place, code, lat, lon in HOTSPOTS:
        # Centre the hotspot in its map cell, so a cell edge doesn't split it in two
        # and hide both halves under the heatmap's floor of 3.
        lat = (math.floor(lat / grid.dlat) + 0.5) * grid.dlat
        lon = (math.floor(lon / grid.dlon) + 0.5) * grid.dlon
        mix = MIX[place]
        for n in range(PER_HOTSPOT[place]):
            category = mix[n % len(mix)] if n < len(mix) else rng.choice(mix)
            stored = rng.choice(FINER.get(category, [DEFAULT_INCIDENT[category]]))
            low, high = SEVERITY[category]
            key = f"{place}-{n}"
            found.append(
                DemoIncident(
                    id=uuid.uuid5(NAMESPACE, f"incident-{key}"),
                    observation_id=uuid.uuid5(NAMESPACE, f"observation-{key}"),
                    place=place,
                    municipality=code,
                    # Within its map cell (about 160 m either way at the default cell size).
                    latitude=round(lat + rng.uniform(-0.45, 0.45) * grid.dlat, 6),
                    longitude=round(lon + rng.uniform(-0.45, 0.45) * grid.dlon, 6),
                    report_category=category,
                    category=stored,
                    severity=round(rng.uniform(low, high), 2),
                    confidence=round(rng.uniform(0.55, 0.9), 2),
                    # Most in the last two days; some up to six days back.
                    hours_ago=round(rng.choice([rng.uniform(0.5, 20), rng.uniform(20, 144)]), 1),
                    verified=rng.random() < 0.4,
                )
            )
    return found


def _subtype(item: DemoIncident) -> str:
    return f"{DEMO_LABEL} {item.category.value.lower().replace('_', ' ')}"


async def seed_incidents(db: Any, now: datetime | None = None) -> tuple[int, int]:
    """Add the demo incidents, or move their times back to recent. Returns (added, refreshed)."""
    now = now or datetime.now(UTC)
    codes = {
        m.code: m.id
        for m in (await db.execute(select(Municipality))).scalars().all()
        if m.code in {"KMC", "LMC", "BMC"}
    }
    added = refreshed = 0
    for item in incidents():
        seen = now - timedelta(hours=item.hours_ago)
        first = seen - timedelta(hours=6)
        point = WKTElement(f"POINT({item.longitude} {item.latitude})", srid=4326)
        row = await db.get(Incident, item.id)
        if row is not None:
            row.first_seen_at, row.last_seen_at = first, seen
            row.location, row.canonical_category = point, item.category
            row.subtype, row.severity_score = _subtype(item), item.severity
            refreshed += 1
            continue
        db.add(
            Incident(
                id=item.id,
                municipality_id=codes.get(item.municipality),
                canonical_category=item.category,
                subtype=_subtype(item),
                location=point,
                status=IncidentStatus.VERIFIED if item.verified else IncidentStatus.UNVERIFIED,
                severity_score=item.severity,
                impact_score=round(min(1.0, item.severity * 0.9 + 0.05), 2),
                priority_score=round(item.severity * item.confidence, 3),
                confidence=item.confidence,
                first_seen_at=first,
                last_seen_at=seen,
                observation_count=1,
                public_visibility_status=(
                    PublicVisibilityState.VERIFIED_PUBLIC
                    if item.verified
                    else PublicVisibilityState.COMMUNITY_REPORTED
                ),
                public_verification_status=(
                    PublicVerificationState.HUMAN_VERIFIED
                    if item.verified
                    else PublicVerificationState.UNVERIFIED
                ),
            )
        )
        await db.flush()
        db.add(
            Observation(
                id=item.observation_id,
                municipality_id=codes.get(item.municipality),
                source_type=ObservationSourceType.CITIZEN,
                source_provider_id=f"demo-seed:{item.id}",
                data_type=ObservationDataType.TEXT,
                submitter_category=item.category,
                event_category=item.category,
                location=point,
                observed_at=first,
                received_at=first,
                description=(
                    f"Synthetic demo report ({item.report_category.value}) near {item.place}."
                ),
                raw_payload={"demo": True, "synthetic": True},
                provenance={"source": "SYNTHETIC_DEMO", "seed": SEED},
                incident_id=item.id,
            )
        )
        await db.flush()
        db.add(
            IncidentObservation(
                incident_id=item.id,
                observation_id=item.observation_id,
                fusion_decision=FusionDecision.NEW_INCIDENT,
                score_version="demo-seed",
                explanation={"demo": True},
            )
        )
        added += 1
    await db.commit()
    return added, refreshed


async def seed_reporters(db: Any, now: datetime) -> None:
    for user_id, subject in REPORTERS:
        if await db.get(User, user_id) is None:
            db.add(
                User(
                    id=user_id,
                    external_subject=subject,
                    role=UserRole.CITIZEN,
                    display_name=f"Demo reporter ({DEMO_LABEL})",
                    is_active=True,
                )
            )
    await db.commit()


def nearest_stretches(
    network: Any, points: list[tuple[str, float, float]]
) -> list[tuple[str, str]]:
    """(place, stretch id) of the nearest drivable road to each point."""
    from app.routing.types import RoutePoint

    found = []
    for place, lat, lon in points:
        snap = network.snap(RoutePoint(lat, lon), Vehicle.CAR, set())
        found.append((place, network.stretches[snap.stretch].id))
    return found


async def seed_road_reports(board: Any, network: Any, now: datetime) -> list[tuple[str, str, str]]:
    """File the demo reporters' road reports and let the usual rules judge each road."""
    since = now - timedelta(days=60)  # established accounts: full citizen weight
    result = []
    plan = [(p, s, 3, RoadCondition.IMPASSABLE) for p, s in nearest_stretches(network, BLOCKED_AT)]
    plan += [(p, s, 1, RoadCondition.DIFFICULT) for p, s in nearest_stretches(network, CAUTION_AT)]
    for place, stretch, reporters, condition in plan:
        for n, (user_id, _) in enumerate(REPORTERS[:reporters]):
            await board.submit_citizen(
                stretch,
                condition,
                reporter=str(user_id),
                notes=f"{DEMO_LABEL} road report near {place}",
                source_key=f"demo-source-{n}",
                device_key=f"demo-device-{n}",
                reporter_since=since,
            )
        verdict = await board.assess(stretch)
        result.append((place, stretch, verdict.status.value))
    return result


async def remove(db: Any) -> tuple[dict[str, int], list[str]]:
    """Delete the demo incidents and their observations. Returns counts and reported roads.

    Road reports are append-only in the database (``road_evidence_items``), so the
    demo reporters' reports stay, labelled, and the roads they marked return to
    normal as those reports fade (within ``rules.Params.max_age``). The caller
    re-assesses the returned roads so their verdicts are current.
    """
    # Also what an earlier version of this module made: every demo observation is
    # marked by its source id.
    seeded = (
        await db.execute(
            select(Observation.id, Observation.incident_id).where(
                Observation.source_provider_id.like("demo-seed:%")
            )
        )
    ).all()
    ids = {item.id for item in incidents()} | {i for _, i in seeded if i is not None}
    observations = {item.observation_id for item in incidents()} | {o for o, _ in seeded}
    reporters = [user_id for user_id, _ in REPORTERS]
    stretches = list(
        (
            await db.execute(
                select(RoadEvidenceItem.road_stretch_id)
                .where(RoadEvidenceItem.reporter_user_id.in_(reporters))
                .distinct()
            )
        )
        .scalars()
        .all()
    )
    links = delete(IncidentObservation).where(IncidentObservation.incident_id.in_(ids))
    counts = {
        "incident links": (await db.execute(links)).rowcount,
        "observations": (
            await db.execute(delete(Observation).where(Observation.id.in_(observations)))
        ).rowcount,
        "incidents": (await db.execute(delete(Incident).where(Incident.id.in_(ids)))).rowcount,
    }
    await db.commit()
    return counts, stretches
