"""The reporter confirms a fix or reopens it, within 7 days and only for their own report."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from app.api.main import app
from app.domain.enums import (
    IncidentStatus,
    PublicVerificationState,
    PublicVisibilityState,
    UserRole,
)
from app.domain.models import Incident
from app.security.auth import get_principal
from app.security.rbac import Principal
from tests.integration.response_helpers import DUE, Response


async def _answer(flow: Response, incident: Incident, answer: str, **extra: Any) -> Any:
    flow.city.act_as(UserRole.CITIZEN)
    return await flow.city.client.post(
        f"/api/v1/incidents/{incident.id}/reporter-response", json={"answer": answer, **extra}
    )


async def test_reporter_confirms_the_fix(flow: Response) -> None:
    incident = await flow.resolved()
    response = await _answer(flow, incident, "CONFIRMED")
    assert response.status_code == 200, response.text
    row = await flow.current(incident)
    assert row.status is IncidentStatus.RESOLVED
    assert row.public_verification_status is PublicVerificationState.RESOLUTION_VERIFIED
    # A confirmed fix is final: it cannot be confirmed twice or reopened by the reporter.
    assert (await _answer(flow, incident, "CONFIRMED")).status_code == 409
    assert (await _answer(flow, incident, "NOT_FIXED")).status_code == 409


async def test_reporter_reopens_and_the_work_can_start_again(flow: Response) -> None:
    incident = await flow.resolved()
    await flow.set_status(
        incident,
        IncidentStatus.RESOLVED,
        public_visibility_status=PublicVisibilityState.RESOLVED_PUBLIC,
    )
    response = await _answer(flow, incident, "NOT_FIXED", note="the hole is back")
    assert response.status_code == 200, response.text
    row = await flow.current(incident)
    assert (row.status, row.resolved_at) == (IncidentStatus.REOPENED, None)
    assert row.public_visibility_status is PublicVisibilityState.VERIFIED_PUBLIC

    again = await flow.post(
        UserRole.MUNICIPAL_OPERATOR,
        f"/incidents/{incident.id}/assignment",
        {"team": "Ward 5 road crew", "due_at": DUE, "notes": "second attempt"},
    )
    assert again.status_code == 200, again.text


async def test_the_seven_days_are_enforced(flow: Response) -> None:
    incident = await flow.resolved()
    old = datetime.now(UTC) - timedelta(days=8)
    await flow.set_status(incident, IncidentStatus.RESOLVED, resolved_at=old)
    assert (await _answer(flow, incident, "CONFIRMED")).status_code == 409
    assert (await _answer(flow, incident, "NOT_FIXED")).status_code == 409

    recent = datetime.now(UTC) - timedelta(days=6, hours=20)
    await flow.set_status(incident, IncidentStatus.RESOLVED, resolved_at=recent)
    assert (await _answer(flow, incident, "CONFIRMED")).status_code == 200


async def test_only_a_reporter_of_this_incident_can_answer(flow: Response) -> None:
    incident = await flow.resolved()
    stranger = Principal(
        user_id=uuid.uuid4(), role=UserRole.CITIZEN, municipality_id=flow.city.municipality_id
    )
    app.dependency_overrides[get_principal] = lambda: stranger
    response = await flow.city.client.post(
        f"/api/v1/incidents/{incident.id}/reporter-response", json={"answer": "CONFIRMED"}
    )
    assert response.status_code == 404
    assert (await flow.current(incident)).public_verification_status is (
        PublicVerificationState.RESOLUTION_PENDING
    )


async def test_nothing_to_answer_before_it_is_resolved(flow: Response) -> None:
    incident = await flow.in_progress()
    assert (await _answer(flow, incident, "CONFIRMED")).status_code == 409
