# ruff: noqa: F811  (the `world` fixture is imported from the road-update tests)
"""Suggested severity and priority: stored apart, never over a staff value, sort only."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import Point
from sqlalchemy import text

from app.domain.core_models import IncidentObservation, MediaAsset, ObservationMedia
from app.domain.enums import (
    FusionDecision,
    IncidentCategory,
    IncidentStatus,
    ObservationDataType,
    ObservationSourceType,
    PublicVisibilityState,
    UserRole,
)
from app.domain.models import Incident, Observation
from app.photoai.models import PhotoAssessment
from app.triage.suggest import refresh
from tests.integration.test_road_updates_api import World, world  # noqa: F401
from tests.unit.test_road_network import LAT

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(60)]

LON = 85.303
POTHOLES = [
    {"class": "pothole", "confidence": 0.9, "box": [0.1, 0.1, 0.5, 0.5]},  # 16% of the photo
    {"class": "pothole", "confidence": 0.8, "box": [0.6, 0.6, 0.7, 0.7]},
]


async def _user(world: World) -> uuid.UUID:
    username = await world.official(UserRole.CITIZEN)
    async with world.factory() as db:
        return uuid.UUID(
            str(
                await db.scalar(
                    text("SELECT id FROM users WHERE external_subject = :s"),
                    {"s": f"test:{username}"},
                )
            )
        )


async def _incident(
    world: World, category: IncidentCategory = IncidentCategory.POTHOLE, **extra: Any
) -> uuid.UUID:
    async with world.factory() as db:
        row = Incident(
            id=uuid.uuid4(),
            municipality_id=await world.municipality("A"),
            canonical_category=category,
            location=from_shape(Point(LON, LAT), srid=4326),
            status=IncidentStatus.VERIFIED,
            first_seen_at=datetime.now(UTC) - timedelta(hours=2),
            public_visibility_status=PublicVisibilityState.VERIFIED_PUBLIC,
            observation_count=0,
            **extra,
        )
        db.add(row)
        await db.commit()
        return row.id


async def _report(
    world: World, incident_id: uuid.UUID, user_id: uuid.UUID | None, detections: Any = None
) -> uuid.UUID:
    """A report of the incident; with ``detections``, a photo the photo check read."""
    async with world.factory() as db:
        obs = Observation(
            id=uuid.uuid4(),
            municipality_id=await world.municipality("A"),
            submitting_user_id=user_id,
            source_type=ObservationSourceType.CITIZEN,
            data_type=ObservationDataType.IMAGE,
            location=from_shape(Point(LON, LAT), srid=4326),
            observed_at=datetime.now(UTC),
            incident_id=incident_id,
        )
        db.add(obs)
        await db.flush()
        db.add(
            IncidentObservation(
                incident_id=incident_id,
                observation_id=obs.id,
                fusion_decision=FusionDecision.SAME_INCIDENT,
                score_version="test",
                explanation={},
            )
        )
        if detections is not None:
            asset = MediaAsset(
                id=uuid.uuid4(),
                storage_key=f"original/test/{uuid.uuid4().hex}.jpg",
                mime_type="image/jpeg",
                size_bytes=10,
                integrity_sha256="0" * 64,
            )
            db.add(asset)
            await db.flush()
            db.add(ObservationMedia(observation_id=obs.id, media_asset_id=asset.id, position=0))
            db.add(
                PhotoAssessment(
                    media_asset_id=asset.id,
                    observation_id=obs.id,
                    status="ASSESSED",
                    model_version="test",
                    detections=detections,
                    assessed_at=datetime.now(UTC),
                )
            )
        incident = await db.get(Incident, incident_id)
        assert incident is not None
        incident.observation_count += 1
        await db.commit()
        return obs.id


async def _row(world: World, incident_id: uuid.UUID) -> Incident:
    async with world.factory() as db:
        row = await db.get(Incident, incident_id)
        assert row is not None
        return row


async def _score(world: World, now: datetime | None = None) -> int:
    async with world.factory() as db:
        return await refresh(db, now)


async def test_scores_are_stored_apart_and_kept_until_something_changes(world: World) -> None:
    incident = await _incident(world)
    await _report(world, incident, await _user(world), POTHOLES)
    assert await _score(world) >= 1
    row = await _row(world, incident)
    assert row.severity_score is None and row.priority_score is None  # staff fields untouched
    assert row.suggestion is not None and row.suggestion["status"] == "SCORED"
    assert row.suggested_severity == 0.65  # 30 pothole + 20 for two + 15 for a large one
    assert row.suggestion["basis"] == "SUGGESTED_BY_RULES"
    edges = await _scalar(world, "SELECT EXISTS (SELECT 1 FROM routing_edges)")
    if not edges:
        assert "Road class (the road map is not loaded)" in row.suggestion["missing"]
    scored_at, changed_at = row.suggestion_at, row.updated_at

    assert await _count_stale(world, incident) == 0  # nothing new: not scored again
    await _report(world, incident, await _user(world))  # a second person joins
    assert await _count_stale(world, incident) == 1
    await _score(world)
    joined = await _row(world, incident)
    assert joined.suggestion_at is not None and scored_at is not None
    assert joined.suggestion_at > scored_at
    assert "2 separate people reported it" in _texts(joined.suggestion["priority"])
    assert joined.updated_at >= changed_at

    later = datetime.now(UTC) + timedelta(seconds=5)
    await _report(world, incident, None, [{"class": "crack", "box": [0, 0, 0.1, 0.1]}])
    assert await _count_stale(world, incident, later) == 1  # a newer photo check


async def test_too_little_known_stays_not_scored(world: World) -> None:
    incident = await _incident(world, IncidentCategory.GARBAGE)
    await _report(world, incident, await _user(world))
    await _score(world)
    row = await _row(world, incident)
    assert row.suggestion is not None and row.suggestion["status"] == "NOT_SCORED"
    assert row.suggestion["label"] == "Not scored yet"
    assert row.suggested_severity is None and row.suggested_priority is None


async def test_staff_values_win_and_the_rules_never_overwrite_them(world: World) -> None:
    incident = await _incident(world)
    await _report(world, incident, await _user(world), POTHOLES)
    await _score(world)
    url = f"/api/v1/incidents/{incident}/priority"
    citizen = await world.token(UserRole.CITIZEN)
    operator = await world.token(UserRole.MUNICIPAL_OPERATOR)
    reviewer = await world.token(UserRole.MUNICIPAL_REVIEWER)
    assert (await world.client.put(url, json={"priority": 0.9}, headers=citizen)).status_code == 403
    assert (
        await world.client.put(url, json={"severity": 0.9}, headers=operator)
    ).status_code == 403
    assert (await world.client.put(url, json={}, headers=reviewer)).status_code == 422
    assert (
        await world.client.put(url, json={"priority": 1.5}, headers=reviewer)
    ).status_code == 422
    set_ = await world.client.put(
        url, json={"priority": 0.95, "reason": "On the ambulance route"}, headers=operator
    )
    assert set_.status_code == 200, set_.text
    triage = set_.json()["triage"]
    assert triage["priority"] == {"value": 0.95, "source": "STAFF"}
    assert triage["severity"]["source"] == "SUGGESTED_BY_RULES"

    await _score(world, datetime.now(UTC) + timedelta(days=1))  # the rules run again
    row = await _row(world, incident)
    assert row.priority_score == 0.95 and row.severity_score is None

    cleared = await world.client.put(url, json={"priority": None}, headers=reviewer)
    assert cleared.json()["triage"]["priority"]["source"] == "SUGGESTED_BY_RULES"


async def test_the_queue_sorts_by_staff_then_suggested_then_not_scored(world: World) -> None:
    suggested = await _incident(world)
    await _report(world, suggested, await _user(world), POTHOLES)
    unscored = await _incident(world, IncidentCategory.GARBAGE)
    await _report(world, unscored, await _user(world))
    staff = await _incident(world, IncidentCategory.GARBAGE, priority_score=0.99)
    await _report(world, staff, await _user(world))
    await _score(world)
    supervisor = await world.token(UserRole.MUNICIPAL_SUPERVISOR)
    queue = await world.client.get(
        "/api/v1/staff/queue?sort=priority&limit=200", headers=supervisor
    )
    assert queue.status_code == 200, queue.text
    order = [i["id"] for i in queue.json()["items"]]
    ours = [i for i in order if i in {str(suggested), str(unscored), str(staff)}]
    assert ours == [str(staff), str(suggested), str(unscored)]
    item = next(i for i in queue.json()["items"] if i["id"] == str(suggested))
    why = item["triage"]
    assert why["priority"]["source"] == "SUGGESTED_BY_RULES"
    assert why["severity"] == {"value": 0.65, "source": "SUGGESTED_BY_RULES", "band": "medium"}
    assert why["suggestion"]["label"] == "Suggested by rules"
    assert "Photo check found 2 potholes" in _texts(why["suggestion"]["severity"])
    assert item["severity"] is None  # the staff value stays empty
    unscored_item = next(i for i in queue.json()["items"] if i["id"] == str(unscored))
    assert unscored_item["triage"]["priority"]["source"] == "NOT_SCORED"


async def test_what_reads_severity_is_unchanged(world: World) -> None:
    incident = await _incident(world)
    await _report(world, incident, await _user(world), POTHOLES)
    supervisor = await world.token(UserRole.MUNICIPAL_SUPERVISOR)
    path = f"/api/v1/incidents/{incident}/inspector"
    before = (await world.client.get(path, headers=supervisor)).json()["incident"]
    public_before = (await world.client.get(f"/api/v1/public/incidents/{incident}")).json()
    await _score(world)
    after = (await world.client.get(path, headers=supervisor)).json()["incident"]
    public_after = (await world.client.get(f"/api/v1/public/incidents/{incident}")).json()
    assert after["triage"]["severity"]["source"] == "SUGGESTED_BY_RULES"
    assert (after["severity"], after["priority"]) == (before["severity"], before["priority"])
    assert after["sla"] == before["sla"]  # service targets read the staff severity only
    assert public_after.get("severity_band") == public_before.get("severity_band")


def _texts(part: dict[str, Any]) -> list[str]:
    return [r["text"] for r in part["reasons"]]


async def _scalar(world: World, sql: str) -> Any:
    async with world.factory() as db:
        return await db.scalar(text(sql))


async def _count_stale(world: World, incident_id: uuid.UUID, now: datetime | None = None) -> int:
    from sqlalchemy import func, select

    from app.triage.suggest import stale

    async with world.factory() as db:
        return int(
            await db.scalar(
                select(func.count())
                .select_from(Incident)
                .where(Incident.id == incident_id, stale(now or datetime.now(UTC)))
            )
            or 0
        )
