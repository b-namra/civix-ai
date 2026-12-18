"""The office is a labelled draft until an official confirms or changes it."""

from __future__ import annotations

from sqlalchemy import update

from app.domain.core_models import AuditLog, Municipality
from app.domain.enums import UserRole
from tests.integration.response_helpers import Response


async def _get(flow: Response, incident_id: object, role: UserRole = UserRole.MUNICIPAL_VIEWER):
    flow.city.act_as(role)
    return await flow.city.client.get(f"/api/v1/incidents/{incident_id}/responsible-office")


async def test_suggestion_is_a_labelled_draft(flow: Response) -> None:
    incident = await flow.new_incident()
    body = (await _get(flow, incident.id)).json()
    assert body["office"]["key"] == "MUNICIPALITY"
    assert (body["status"], body["draft"]) == ("DRAFT_SUGGESTION", True)
    assert "Draft" in body["notice"]
    assert {o["key"] for o in body["available_offices"]} >= {"WARD_OFFICE", "WATER_UTILITY"}


async def test_an_official_changes_it_and_it_is_recorded(flow: Response) -> None:
    incident = await flow.new_incident()
    url = f"/incidents/{incident.id}/responsible-office"
    bad = await flow.post(UserRole.MUNICIPAL_OPERATOR, url, {"office": "MOON", "reason": "test it"})
    assert bad.status_code == 422

    done = await flow.post(
        UserRole.MUNICIPAL_OPERATOR, url, {"office": "WARD_OFFICE", "reason": "ward handles this"}
    )
    assert done.status_code == 200, done.text
    assert (done.json()["status"], done.json()["draft"]) == ("CHOSEN_BY_OFFICIAL", False)
    assert (await flow.current(incident)).assigned_authority == "WARD_OFFICE"
    again = (await _get(flow, incident.id)).json()
    assert again["office"]["key"] == "WARD_OFFICE" and again["notice"] is None
    audits = await flow.city.rows(AuditLog, AuditLog.action == "incident.office.set")
    assert [a.reason for a in audits if a.resource_id == str(incident.id)] == ["ward handles this"]


async def test_choosing_needs_the_assign_permission(flow: Response) -> None:
    incident = await flow.new_incident()
    url = f"/incidents/{incident.id}/responsible-office"
    viewer = await flow.post(
        UserRole.MUNICIPAL_VIEWER, url, {"office": "WARD_OFFICE", "reason": "just looking"}
    )
    assert viewer.status_code == 403
    assert (await _get(flow, incident.id, UserRole.CITIZEN)).status_code == 403


async def test_the_municipality_table_is_used(flow: Response) -> None:
    incident = await flow.new_incident()
    async with flow.city.factory() as session, session.begin():
        await session.execute(
            update(Municipality)
            .where(Municipality.id == flow.city.municipality_id)
            .values(
                configuration={"responsible_offices": {"categories": {"POTHOLE": "WARD_OFFICE"}}}
            )
        )
    body = (await _get(flow, incident.id)).json()
    assert (body["office"]["key"], body["draft"]) == ("WARD_OFFICE", True)
