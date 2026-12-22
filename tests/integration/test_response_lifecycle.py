"""Start work, resolve with proof, and the state machine behind review and assignment."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.domain.core_models import AuditLog, DomainEvent
from app.domain.enums import IncidentStatus, PublicVerificationState, UserRole
from app.domain.models import IncidentEvent
from tests.integration.response_helpers import DUE, Response


async def test_start_work_makes_resolution_possible(flow: Response) -> None:
    incident = await flow.assigned()
    too_early = await flow.resolve(incident)
    assert too_early.status_code == 409

    started = await flow.post(UserRole.MUNICIPAL_OPERATOR, f"/incidents/{incident.id}/start-work")
    assert started.status_code == 200
    assert (await flow.current(incident)).status is IncidentStatus.IN_PROGRESS
    again = await flow.post(UserRole.MUNICIPAL_OPERATOR, f"/incidents/{incident.id}/start-work")
    assert again.status_code == 409

    resolved = await flow.resolve(incident)
    assert resolved.status_code == 200, resolved.text
    row = await flow.current(incident)
    assert row.status is IncidentStatus.RESOLVED
    assert row.public_verification_status is PublicVerificationState.RESOLUTION_PENDING
    until = datetime.fromisoformat(resolved.json()["reporter_can_respond_until"])
    assert timedelta(days=6, hours=23) < until - datetime.now(UTC) <= timedelta(days=7)

    events = await flow.city.rows(IncidentEvent, IncidentEvent.incident_id == incident.id)
    trail = [e.event_type for e in sorted(events, key=lambda e: e.timestamp)]
    assert trail[-5:] == [
        "human_review",
        "incident_acknowledged",
        "incident_assigned",
        "work_started",
        "incident_resolved",
    ]
    audits = await flow.city.rows(AuditLog, AuditLog.resource_id == str(incident.id))
    assert {"incident.start_work", "incident.resolve"} <= {a.action for a in audits}


async def test_resolution_needs_a_new_photo_and_a_note(flow: Response) -> None:
    incident = await flow.in_progress()
    operator = UserRole.MUNICIPAL_OPERATOR
    url = f"/incidents/{incident.id}/resolution"
    base = {"resolution_type": "REPAIRED", "notes": "filled and levelled"}

    assert (await flow.post(operator, url, base)).status_code == 422
    no_note = {**base, "notes": "", "after_photo_media_asset_id": str(await flow.asset())}
    assert (await flow.post(operator, url, no_note)).status_code == 422
    unknown = {**base, "after_photo_media_asset_id": "00000000-0000-0000-0000-00000000dead"}
    assert (await flow.post(operator, url, unknown)).status_code == 422
    assert (await flow.current(incident)).status is IncidentStatus.IN_PROGRESS


async def test_dismissed_incident_cannot_be_verified_or_assigned(flow: Response) -> None:
    incident = await flow.new_incident()
    await flow.set_status(incident, IncidentStatus.DISMISSED)

    review = await flow.post(
        UserRole.MUNICIPAL_REVIEWER, f"/incidents/{incident.id}/review", {"decision": "CONFIRMED"}
    )
    assert review.status_code == 409
    assign = await flow.post(
        UserRole.MUNICIPAL_OPERATOR,
        f"/incidents/{incident.id}/assignment",
        {"team": "Ward 5 road crew", "due_at": DUE, "notes": "fix it this week"},
    )
    assert assign.status_code == 409
    assert (await flow.current(incident)).status is IncidentStatus.DISMISSED


async def test_steps_cannot_be_skipped(flow: Response) -> None:
    detected = await flow.new_incident()
    operator = UserRole.MUNICIPAL_OPERATOR
    assign = {"team": "Ward 5 road crew", "due_at": DUE, "notes": "fix it this week"}
    assert (
        await flow.post(operator, f"/incidents/{detected.id}/assignment", assign)
    ).status_code == 409
    assert (await flow.post(operator, f"/incidents/{detected.id}/start-work")).status_code == 409

    verified = await flow.verified(metres_north=500)
    assert (await flow.post(operator, f"/incidents/{verified.id}/start-work")).status_code == 409
    assert (await flow.resolve(verified)).status_code == 409
    assert (await flow.current(verified)).status is IncidentStatus.VERIFIED


async def test_review_does_not_pull_a_working_incident_back(flow: Response) -> None:
    incident = await flow.in_progress()
    review = await flow.post(
        UserRole.MUNICIPAL_REVIEWER,
        f"/incidents/{incident.id}/review",
        {"decision": "CORRECTED", "severity_correction": 0.9},
    )
    assert review.status_code == 201
    row = await flow.current(incident)
    assert (row.status, row.severity_score) == (IncidentStatus.IN_PROGRESS, 0.9)


async def test_reassigning_keeps_the_assigned_status(flow: Response) -> None:
    incident = await flow.assigned()
    again = await flow.post(
        UserRole.MUNICIPAL_OPERATOR,
        f"/incidents/{incident.id}/assignment",
        {"team": "Another crew", "due_at": DUE, "notes": "reassigned"},
    )
    assert again.status_code == 200
    row = await flow.current(incident)
    assert (row.status, row.assigned_entity) == (IncidentStatus.ASSIGNED, "Another crew")


async def test_the_assignment_notes_reach_the_event_the_inspector_reads(flow: Response) -> None:
    incident = await flow.assigned()
    notes = "Bring the cold-mix truck; the shop at the corner has keys to the yard."
    again = await flow.post(
        UserRole.MUNICIPAL_OPERATOR,
        f"/incidents/{incident.id}/assignment",
        {"team": "Ward 5 road crew", "due_at": DUE, "notes": notes},
    )
    assert again.status_code == 200, again.text

    flow.city.act_as(UserRole.MUNICIPAL_SUPERVISOR)  # the actions timeline needs audit rights
    actions = await flow.city.client.get(f"/api/v1/incidents/{incident.id}/actions")
    assert actions.status_code == 200, actions.text
    assigned = [a for a in actions.json() if a["event_type"] == "incident_assigned"][-1]
    assert assigned["explanation"] == notes
    assert assigned["metadata"]["notes"] == notes
    assert assigned["metadata"]["team"] == "Ward 5 road crew"

    outbox = await flow.city.rows(
        DomainEvent,
        DomainEvent.aggregate_id == incident.id,
        DomainEvent.event_type == "incident.assigned",
    )
    assert notes in [event.payload.get("notes") for event in outbox]
