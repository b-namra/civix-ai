"""Complaint text for an incident: right office, right ward, and nothing private."""

from __future__ import annotations

from app.domain.enums import IncidentStatus, UserRole
from tests.integration.response_helpers import Response


async def _complaint(flow: Response, incident_id: object, query: str = "") -> object:
    flow.city.act_as(UserRole.MUNICIPAL_VIEWER)
    return await flow.city.client.get(f"/api/v1/incidents/{incident_id}/complaint{query}")


async def test_complaint_names_the_ward_and_the_suggested_office(flow: Response) -> None:
    await flow.ward("5", "Baneshwor")
    incident = await flow.new_incident()
    response = await _complaint(flow, incident.id)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["office"]["key"] == "MUNICIPALITY"
    assert body["office_is_draft"] is True and "Draft" in body["notice"]
    assert "Ward 5 (Baneshwor)" in body["english"] and "Municipal Office" in body["english"]
    assert "वडा नं. 5 (Baneshwor)" in body["nepali"] and "नगरपालिका कार्यालय" in body["nepali"]
    assert str(incident.id) in body["english"]


async def test_the_letter_leaks_nothing_the_reporter_wrote(flow: Response) -> None:
    incident = await flow.new_incident()
    body = (await _complaint(flow, incident.id)).json()
    # The test report's description is "test report"; the letter must not repeat it,
    # nor the reporter's id.
    for text in (body["english"], body["nepali"]):
        assert "test report" not in text
        assert str(flow.city.users[UserRole.CITIZEN]) not in text


async def test_naming_another_office_is_a_choice_not_a_draft(flow: Response) -> None:
    incident = await flow.new_incident()
    body = (await _complaint(flow, incident.id, "?office=WATER_UTILITY")).json()
    assert body["office"]["key"] == "WATER_UTILITY" and body["office_is_draft"] is False
    assert "Water Supply Utility" in body["english"] and "खानेपानी संस्था" in body["nepali"]
    assert (await _complaint(flow, incident.id, "?office=MOON")).status_code == 422


async def test_a_dismissed_incident_has_no_complaint(flow: Response) -> None:
    incident = await flow.new_incident()
    await flow.set_status(incident, IncidentStatus.DISMISSED)
    assert (await _complaint(flow, incident.id)).status_code == 409
