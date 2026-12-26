"""Baseline merging gives one incident with a report count; staff can split a report off;
each incident routes to an office, by ward or by municipality, with a fallback."""

from __future__ import annotations

import uuid

from sqlalchemy import update

from app.domain.core_models import AuditLog, Municipality, Ward
from app.domain.enums import UserRole
from app.domain.models import Incident, Observation
from tests.integration.response_helpers import Response


async def test_close_reports_of_one_category_become_one_incident_and_staff_can_split(
    flow: Response,
) -> None:
    city = flow.city
    first = await flow.new_incident(category="FLOOD")
    await city.report(10, "FLOOD")  # 10 m away, same category: the same flood
    [incident] = await city.incidents()
    assert incident.id == first.id and incident.observation_count == 2

    reports = await city.rows(Observation, Observation.incident_id == incident.id)
    second = max(reports, key=lambda o: o.created_at)
    url = f"/duplicates/observations/{second.id}/split"
    citizen = await flow.post(UserRole.CITIZEN, url, {"reason": "not the same"})
    assert citizen.status_code == 403
    done = await flow.post(UserRole.MUNICIPAL_REVIEWER, url, {"reason": "a different street"})
    assert done.status_code == 201, done.text
    body = done.json()
    assert body["from_report_count"] == 1

    incidents = {i.id: i for i in await city.incidents()}
    assert incidents[incident.id].observation_count == 1
    split = incidents[uuid.UUID(body["new_incident_id"])]
    assert (split.observation_count, split.canonical_category.value) == (1, "FLOOD")
    audits = await city.rows(AuditLog, AuditLog.action == "incident.split")
    assert [a.reason for a in audits] == ["a different street"]

    # The last report of an incident can't be split off: there's nothing to split from.
    only = await city.rows(Observation, Observation.incident_id == incident.id)
    again = await flow.post(
        UserRole.MUNICIPAL_REVIEWER,
        f"/duplicates/observations/{only[0].id}/split",
        {"reason": "try anyway"},
    )
    assert again.status_code == 409


async def _office(flow: Response, incident_id: object) -> dict:  # type: ignore[type-arg]
    flow.city.act_as(UserRole.MUNICIPAL_VIEWER)
    response = await flow.city.client.get(f"/api/v1/incidents/{incident_id}/responsible-office")
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


async def test_a_ward_problem_goes_to_its_ward_or_else_the_municipality(flow: Response) -> None:
    outside = await flow.new_incident(metres_north=2000, category="FALLEN_TREE")
    await flow.ward("5", around_north=0)
    inside = await flow.new_incident(category="FALLEN_TREE")

    here = await _office(flow, inside.id)
    assert here["office"]["key"] == "WARD_OFFICE"
    assert here["office"]["name_en"] == "Ward Office, ward 5"
    assert "in ward 5" in here["basis"]

    away = await _office(flow, outside.id)
    assert away["office"]["key"] == "MUNICIPALITY"
    assert "no ward boundary" in away["basis"]


async def test_another_municipalitys_ward_does_not_claim_the_incident(flow: Response) -> None:
    city = flow.city
    other_id = uuid.uuid4()
    async with city.factory() as session, session.begin():
        session.add(Municipality(id=other_id, code=other_id.hex, name="Neighbour"))
        await session.flush()
        d = 300 / 111_195
        ring = (
            f"{85.324 - d} {27.717 - d}, {85.324 + d} {27.717 - d}, "
            f"{85.324 + d} {27.717 + d}, {85.324 - d} {27.717 + d}, {85.324 - d} {27.717 - d}"
        )
        session.add(
            Ward(
                id=uuid.uuid4(),
                municipality_id=other_id,
                code="9",
                geometry=f"SRID=4326;MULTIPOLYGON((({ring})))",
            )
        )
    await flow.ward("2", around_north=2000)  # our own wards are elsewhere
    try:
        incident = await flow.new_incident(category="ILLEGAL_DUMPING")
        body = await _office(flow, incident.id)
        # The neighbour's ward 9 covers the spot but is not ours: our municipality decides.
        assert body["office"]["key"] == "MUNICIPALITY"
        assert "ward 9" not in body["office"]["name_en"]
    finally:
        async with city.factory() as session, session.begin():
            await session.execute(Ward.__table__.delete().where(Ward.municipality_id == other_id))
            await session.execute(
                Municipality.__table__.delete().where(Municipality.id == other_id)
            )


async def test_an_office_no_longer_listed_falls_back_to_the_suggestion(flow: Response) -> None:
    incident = await flow.new_incident()  # a pothole: the municipal office by default
    async with flow.city.factory() as session, session.begin():
        await session.execute(
            update(Incident)
            .where(Incident.id == incident.id)
            .values(assigned_authority="TRAFFIC_POLICE")
        )
    body = await _office(flow, incident.id)
    assert (body["office"]["key"], body["status"]) == ("MUNICIPALITY", "DRAFT_SUGGESTION")
    assert "TRAFFIC_POLICE" in body["basis"] and "no longer listed" in body["basis"]
