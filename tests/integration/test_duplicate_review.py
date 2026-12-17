"""Officials decide possible duplicates; every decision is logged and reversible."""

from __future__ import annotations

import uuid
from typing import Any

from app.domain.core_models import AuditLog, PublicVisibilityDecision
from app.domain.enums import IncidentStatus, PublicVisibilityState, UserRole
from app.domain.models import Incident
from app.services.report_pipeline import MERGE_REVIEW
from tests.integration.conftest import City

REASON = {"reason": "checked on site"}


async def _flagged_pair(city: City) -> tuple[Incident, Incident]:
    """An incident and a later, uncertain one 100 m away. Leaves an official signed in."""
    await city.report()
    [first] = await city.incidents()
    await city.report(metres_north=100)
    [second] = [item for item in await city.incidents() if item.id != first.id]
    city.act_as(UserRole.MUNICIPAL_REVIEWER)
    return first, second


async def _merge(city: City, source: Incident, target: Incident) -> Any:
    return await city.client.post(
        f"/api/v1/duplicates/{source.id}/merge",
        json={"target_incident_id": str(target.id), **REASON},
    )


async def _state(city: City, incident: Incident) -> tuple[Any, ...]:
    [row] = await city.rows(Incident, Incident.id == incident.id)
    return (
        row.status,
        row.operational_status,
        row.observation_count,
        row.public_visibility_status,
        row.first_seen_at,
        row.last_seen_at,
    )


async def _actions(city: City) -> list[str]:
    rows = await city.rows(AuditLog, AuditLog.municipality_id == city.municipality_id)
    return sorted(row.action for row in rows)


async def _links(city: City) -> set[tuple[Any, ...]]:
    return {
        (x.incident_id, x.observation_id, x.fusion_decision, x.fusion_score, x.score_version)
        for x in await city.links()
    }


async def test_merge_then_undo_restores_both_incidents(city: City) -> None:
    first, second = await _flagged_pair(city)
    before = (await _state(city, first), await _state(city, second), await _links(city))

    [listed] = (await city.client.get("/api/v1/duplicates")).json()
    assert listed["id"] == str(second.id)
    assert [c["id"] for c in listed["candidates"]] == [str(first.id)]
    assert listed["candidates"][0]["signal_count"] == 3

    merged = await _merge(city, second, first)
    assert merged.status_code == 201, merged.text
    assert (await _state(city, first))[2] == 2
    assert (await _state(city, second))[:3] == (IncidentStatus.DISMISSED, "MERGED", 0)
    assert {link.incident_id for link in await city.links()} == {first.id}
    assert (await city.client.get("/api/v1/duplicates")).json() == []

    url = f"/api/v1/duplicates/merges/{merged.json()['merge_id']}/undo"
    undone = await city.client.post(url, json=REASON)
    assert undone.status_code == 200, undone.text
    assert undone.json()["observations_added_since_merge"] == []
    assert (await _state(city, first), await _state(city, second), await _links(city)) == before
    assert (await city.client.post(url, json=REASON)).status_code == 409

    assert await _actions(city) == [
        "incident.duplicates.list",
        "incident.duplicates.list",
        "incident.merge",
        "incident.merge_undo",
    ]


async def test_keep_separate_clears_the_flag_and_is_logged(city: City) -> None:
    first, second = await _flagged_pair(city)
    url = f"/api/v1/duplicates/{second.id}/keep-separate"

    assert (await city.client.post(url, json=REASON)).status_code == 200
    assert (await _state(city, second))[1] is None
    assert (await _state(city, first))[2] == (await _state(city, second))[2] == 1
    assert (await city.client.get("/api/v1/duplicates")).json() == []
    assert (await city.client.post(url, json=REASON)).status_code == 409
    assert "incident.keep_separate" in await _actions(city)


async def test_later_reports_stay_on_the_target_after_undo(city: City) -> None:
    first, second = await _flagged_pair(city)
    merge_id = (await _merge(city, second, first)).json()["merge_id"]
    city.act_as(UserRole.CITIZEN)
    await city.report(metres_north=1)
    [later] = [i for i in await city.incidents() if i.id not in (first.id, second.id)]
    city.act_as(UserRole.MUNICIPAL_REVIEWER)
    # The merged-away incident is not a candidate any more.
    [listed] = (await city.client.get("/api/v1/duplicates")).json()
    assert (listed["id"], [c["id"] for c in listed["candidates"]]) == (
        str(later.id),
        [str(first.id)],
    )
    assert (await _merge(city, later, first)).status_code == 201

    undone = await city.client.post(f"/api/v1/duplicates/merges/{merge_id}/undo", json=REASON)

    assert len(undone.json()["observations_added_since_merge"]) == 1
    assert (await _state(city, first))[2] == 2
    assert (await _state(city, second))[2] == 1


async def test_only_officials_of_the_same_municipality_may_decide(city: City) -> None:
    first, second = await _flagged_pair(city)
    for role in (UserRole.CITIZEN, UserRole.MUNICIPAL_OPERATOR):
        city.act_as(role)
        assert (await city.client.get("/api/v1/duplicates")).status_code == 403
        assert (await _merge(city, second, first)).status_code == 403

    city.act_as(UserRole.MUNICIPAL_REVIEWER, municipality_id=uuid.uuid4())
    assert (await _merge(city, second, first)).status_code == 404
    assert (await _state(city, second))[1] == MERGE_REVIEW


async def test_merging_a_public_incident_hides_it_until_undone(city: City) -> None:
    first, second = await _flagged_pair(city)
    async with city.factory() as session, session.begin():
        row = await session.get(Incident, second.id)
        row.public_visibility_status = PublicVisibilityState.COMMUNITY_REPORTED

    # A reviewer may not change what the public sees.
    assert (await _merge(city, second, first)).status_code == 403

    city.act_as(UserRole.MUNICIPAL_SUPERVISOR)
    merge_id = (await _merge(city, second, first)).json()["merge_id"]
    assert (await _state(city, second))[3] is PublicVisibilityState.PRIVATE_REVIEW
    await city.client.post(f"/api/v1/duplicates/merges/{merge_id}/undo", json=REASON)
    assert (await _state(city, second))[3] is PublicVisibilityState.COMMUNITY_REPORTED
    decisions = await city.rows(
        PublicVisibilityDecision, PublicVisibilityDecision.incident_id == second.id
    )
    assert len(decisions) == 2
