# ruff: noqa: F811  (the `world` fixture is imported from the road-update tests)
"""Analytics: counts, resolution times, service targets, worst roads, CSV."""

from __future__ import annotations

import csv
import io
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.domain.enums import IncidentCategory, IncidentStatus, UserRole
from app.domain.models import Incident
from app.roadevidence.models import RoadAssessmentRow, RoadEvidenceItem
from tests.integration.test_phase_d_gate import _citizen
from tests.integration.test_road_updates_api import World, world  # noqa: F401
from tests.integration.test_staff_work import _incident

pytestmark = pytest.mark.asyncio
STRETCH = "test-analytics-stretch"


async def _records(world: World) -> None:
    now = datetime.now(UTC)
    fixed = await _incident(world, IncidentCategory.GARBAGE, severity=0.9, hours_ago=48)
    await _incident(world, IncidentCategory.POTHOLE, severity=0.9, hours_ago=100)  # overdue
    await _incident(world, IncidentCategory.POTHOLE, status=IncidentStatus.DISMISSED)
    await _incident(world, IncidentCategory.GARBAGE, municipality="B")
    async with world.factory() as db:
        row = await db.get(Incident, fixed)
        assert row is not None
        row.status, row.resolved_at = (
            IncidentStatus.RESOLVED,
            row.first_seen_at + timedelta(hours=10),
        )
        row.created_at = row.first_seen_at
        for minutes in (30, 20):
            db.add(
                RoadEvidenceItem(
                    id=uuid.uuid4(),
                    road_stretch_id=STRETCH,
                    kind="CITIZEN_REPORT",
                    condition="IMPASSABLE",
                    observed_at=now - timedelta(minutes=minutes),
                )
            )
        for status, hours_ago in (("LIKELY_BLOCKED", 3), ("OPEN", 1)):
            db.add(
                RoadAssessmentRow(
                    id=uuid.uuid4(),
                    road_stretch_id=STRETCH,
                    status=status,
                    confidence=0.6,
                    reasons=[],
                    inputs={},
                    computed_at=now - timedelta(hours=hours_ago),
                )
            )
        await db.commit()


async def test_analytics_figures_and_csv(world: World) -> None:
    await _records(world)
    staff = await world.token(UserRole.MUNICIPAL_VIEWER)
    response = await world.client.get(
        "/api/v1/staff/analytics", params={"bucket": "day"}, headers=staff
    )
    assert response.status_code == 200, response.text
    body = response.json()
    summary = body["summary"]
    assert (summary["reported"], summary["resolved"], summary["dismissed"]) == (3, 1, 1)
    assert summary["open_now"] == 1 and summary["overdue_now"] == 1
    assert summary["median_hours_to_resolve"] == 10.0
    assert (summary["sla_met"], summary["sla_missed"]) == (1, 0)  # garbage high: 24 h
    garbage = next(c for c in body["by_category"] if c["report_category"] == "garbage")
    assert (garbage["reported"], garbage["resolved"]) == (1, 1)
    assert sum(p["reported"] for p in body["over_time"]) == 3
    assert sum(p["resolved"] for p in body["over_time"]) == 1
    [road] = [r for r in body["worst_roads"]["by_reports"] if r["road_stretch_id"] == STRETCH]
    assert road["reports"] == 2
    [flagged] = [
        r for r in body["worst_roads"]["by_hours_flagged"] if r["road_stretch_id"] == STRETCH
    ]
    assert flagged["hours_flagged"] == 2.0 and flagged["worst_status"] == "LIKELY_BLOCKED"

    exported = await world.client.get(
        "/api/v1/staff/analytics",
        params={"format": "csv", "section": "by_category"},
        headers=staff,
    )
    assert exported.status_code == 200
    assert exported.headers["content-type"].startswith("text/csv")
    assert "attachment" in exported.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(exported.text)))
    assert [r["report_category"] for r in rows][:2] == ["road_damage", "garbage"]
    assert rows[1]["resolved"] == "1"

    only = await world.client.get(
        "/api/v1/staff/analytics", params={"category": "garbage"}, headers=staff
    )
    assert only.json()["summary"]["reported"] == 1
    no_section = await world.client.get(
        "/api/v1/staff/analytics", params={"format": "csv"}, headers=staff
    )
    assert no_section.status_code == 422
    backwards = await world.client.get(
        "/api/v1/staff/analytics",
        params={"from": "2026-12-20T00:00:00Z", "to": "2026-12-01T00:00:00Z"},
        headers=staff,
    )
    assert backwards.status_code == 422
    citizen = await _citizen(world, age_days=30)
    assert (await world.client.get("/api/v1/staff/analytics", headers=citizen)).status_code == 403
