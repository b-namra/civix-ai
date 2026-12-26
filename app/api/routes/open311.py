"""Read-only Open311 GeoReport v2 (JSON): the public can list services and requests.

Only incidents that are already public are shown, using the same rule as the
public map. The text of a request is generated here from the category; nothing
a reporter or an official wrote, and nothing about who they are, is exposed.
There is no POST: citizens report through the Civix apps, not through Open311.

Endpoints (JSON only), under ``/open311/v2``:

* ``GET /discovery.json``: the Open311 discovery document;
* ``GET /services.json`` and ``GET /services/{service_code}.json`` (no extra attributes);
* ``GET /requests.json`` and ``GET /requests/{service_request_id}.json``.

Every call accepts ``jurisdiction_id`` (a municipality code). Errors use the
GeoReport form: ``[{"code": 400, "description": "..."}]``.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.public import PUBLIC_STATES
from app.application.complaint_text import CATEGORY_EN
from app.application.geometry import geometry_to_point
from app.application.offices import office_table
from app.domain.core_models import Municipality
from app.domain.enums import IncidentCategory, IncidentStatus
from app.domain.models import Incident
from app.infrastructure.database import get_db

router = APIRouter(prefix="/open311/v2", tags=["open311"])

#: GeoReport v2 limits a response to 1000 requests and defaults to the last 90 days.
MAX_REQUESTS = 1000
DEFAULT_WINDOW = timedelta(days=90)

_GROUP: dict[IncidentCategory, str] = {
    IncidentCategory.POTHOLE: "roads",
    IncidentCategory.ROAD_DAMAGE: "roads",
    IncidentCategory.SINKHOLE: "roads",
    IncidentCategory.ROAD_OBSTRUCTION: "roads",
    IncidentCategory.CONSTRUCTION_DISRUPTION: "roads",
    IncidentCategory.FALLEN_TREE: "roads",
    IncidentCategory.GARBAGE: "sanitation",
    IncidentCategory.ILLEGAL_DUMPING: "sanitation",
    IncidentCategory.WATERLOGGING: "water",
    IncidentCategory.FLOOD: "water",
    IncidentCategory.LANDSLIDE: "hazards",
    IncidentCategory.INFRASTRUCTURE_DAMAGE: "infrastructure",
    IncidentCategory.UTILITY_DISRUPTION: "utilities",
    IncidentCategory.OTHER: "other",
}

_NOTES: dict[IncidentStatus, str] = {
    IncidentStatus.DETECTED: "Reported by the public. Not yet checked.",
    IncidentStatus.UNVERIFIED: "Reported by the public. Not yet checked.",
    IncidentStatus.VERIFIED: "Checked by the municipality.",
    IncidentStatus.ACKNOWLEDGED: "Acknowledged by the municipality.",
    IncidentStatus.ASSIGNED: "Assigned to a team.",
    IncidentStatus.IN_PROGRESS: "Work is in progress.",
    IncidentStatus.REOPENED: "Reopened because the problem is still there.",
    IncidentStatus.RESOLVED: "Marked as fixed.",
    IncidentStatus.DISMISSED: "Closed.",
}


def _name(category: IncidentCategory) -> str:
    return CATEGORY_EN[category].capitalize()


def _status(incident: Incident) -> str:
    return "closed" if incident.status is IncidentStatus.RESOLVED else "open"


def _request(incident: Incident, configuration: dict[str, Any] | None) -> dict[str, Any]:
    point = geometry_to_point(incident.location)
    table = office_table(configuration)
    chosen = table.get(incident.assigned_authority)  # only an official's choice, not a draft
    requested = incident.first_seen_at or incident.created_at
    count = max(incident.observation_count, 1)
    return {
        "service_request_id": str(incident.id),
        "status": _status(incident),
        "status_notes": _NOTES[incident.status],
        "service_name": _name(incident.canonical_category),
        "service_code": incident.canonical_category.value,
        "description": f"{_name(incident.canonical_category)}, reported by {count} "
        + ("person" if count == 1 else "people"),
        "agency_responsible": chosen.name_en if chosen else None,
        "service_notice": None,
        "requested_datetime": requested.isoformat(),
        "updated_datetime": incident.updated_at.isoformat(),
        "expected_datetime": None,
        "address": None,
        "address_id": None,
        "zipcode": None,
        "lat": point.latitude if point else None,
        "long": point.longitude if point else None,
        "media_url": None,
    }


def _error(code: int, description: str) -> JSONResponse:
    """A GeoReport v2 error: a list of ``{"code", "description"}``."""
    return JSONResponse([{"code": code, "description": description}], status_code=code)


async def _jurisdiction(session: AsyncSession, jurisdiction_id: str | None) -> JSONResponse | None:
    """None when no jurisdiction was given or it is a known municipality code."""
    if not jurisdiction_id:
        return None
    found = await session.scalar(
        select(Municipality.id).where(Municipality.code == jurisdiction_id)
    )
    return None if found else _error(404, f"Unknown jurisdiction_id: {jurisdiction_id}")


def _service(category: IncidentCategory) -> dict[str, Any]:
    return {
        "service_code": category.value,
        "service_name": _name(category),
        "description": f"Report or follow a {CATEGORY_EN[category]}.",
        "metadata": False,
        "type": "realtime",
        "keywords": CATEGORY_EN[category],
        "group": _GROUP[category],
    }


def _csv(value: str | None) -> list[str]:
    return [part.strip() for part in value.split(",") if part.strip()] if value else []


@router.get("/discovery.json")
async def discovery(request: Request) -> dict[str, Any]:
    """Where this GeoReport v2 service is and what it supports (Open311 discovery)."""
    base = str(request.url).removesuffix("/discovery.json")
    return {
        "changeset": "2026-12-19T00:00:00+00:00",
        "contact": "Civix AI project team",
        "key_service": "No API key: this service is read-only.",
        "endpoints": [
            {
                "specification": "http://wiki.open311.org/GeoReport_v2",
                "url": base,
                "changeset": "2026-12-19T00:00:00+00:00",
                "type": "production",
                "formats": ["application/json"],
            }
        ],
    }


@router.get("/services.json", response_model=None)
async def services(
    jurisdiction_id: str | None = Query(default=None, description="Municipality code"),
    session: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]] | JSONResponse:
    if (problem := await _jurisdiction(session, jurisdiction_id)) is not None:
        return problem
    return [_service(category) for category in IncidentCategory]


@router.get("/services/{service_code}.json", response_model=None)
async def service_definition(
    service_code: str,
    jurisdiction_id: str | None = Query(default=None, description="Municipality code"),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any] | JSONResponse:
    """Services take no extra attributes (``metadata`` is false), so the list is empty."""
    if (problem := await _jurisdiction(session, jurisdiction_id)) is not None:
        return problem
    if service_code not in IncidentCategory.values():
        return _error(404, f"Unknown service_code: {service_code}")
    return {"service_code": service_code, "attributes": []}


@router.get("/requests.json", response_model=None)
async def requests(
    service_request_id: str | None = Query(default=None, description="Comma-separated ids"),
    service_code: str | None = Query(default=None, description="Comma-separated categories"),
    status: str | None = Query(default=None, description="open, closed or open,closed"),
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    jurisdiction_id: str | None = Query(default=None, description="Municipality code"),
    session: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]] | JSONResponse:
    if (problem := await _jurisdiction(session, jurisdiction_id)) is not None:
        return problem
    query = (
        select(Incident, Municipality.configuration)
        .outerjoin(Municipality, Municipality.id == Incident.municipality_id)
        .where(
            Incident.public_visibility_status.in_(PUBLIC_STATES),
            Incident.status != IncidentStatus.DISMISSED,
        )
    )
    ids = _csv(service_request_id)
    if ids:
        try:
            query = query.where(Incident.id.in_([UUID(value) for value in ids]))
        except ValueError:
            return _error(400, "Invalid service_request_id")
    codes = _csv(service_code)
    if codes:
        unknown = [code for code in codes if code not in IncidentCategory.values()]
        if unknown:
            return _error(400, f"Unknown service_code: {unknown[0]}")
        query = query.where(Incident.canonical_category.in_([IncidentCategory(c) for c in codes]))
    wanted = {value.lower() for value in _csv(status)}
    if not wanted <= {"open", "closed"}:
        return _error(400, "status must be open, closed or both")
    if wanted == {"open"}:
        query = query.where(Incident.status != IncidentStatus.RESOLVED)
    elif wanted == {"closed"}:
        query = query.where(Incident.status == IncidentStatus.RESOLVED)
    if jurisdiction_id:
        query = query.where(Municipality.code == jurisdiction_id)

    requested = func.coalesce(Incident.first_seen_at, Incident.created_at)
    if not ids:
        if start_date is None and end_date is None:
            start_date = datetime.now(UTC) - DEFAULT_WINDOW
        if start_date is not None:
            query = query.where(requested >= start_date)
        if end_date is not None:
            query = query.where(requested <= end_date)

    result = await session.execute(query.order_by(requested.desc()).limit(MAX_REQUESTS))
    return [_request(incident, configuration) for incident, configuration in result.all()]


@router.get("/requests/{service_request_id}.json", response_model=None)
async def request_by_id(
    service_request_id: str,
    jurisdiction_id: str | None = Query(default=None, description="Municipality code"),
    session: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]] | JSONResponse:
    if (problem := await _jurisdiction(session, jurisdiction_id)) is not None:
        return problem
    try:
        incident_id = UUID(service_request_id)
    except ValueError:
        return _error(404, "Service request not found")
    query = (
        select(Incident, Municipality.configuration)
        .outerjoin(Municipality, Municipality.id == Incident.municipality_id)
        .where(
            Incident.id == incident_id,
            Incident.public_visibility_status.in_(PUBLIC_STATES),
            Incident.status != IncidentStatus.DISMISSED,
        )
    )
    if jurisdiction_id:
        query = query.where(Municipality.code == jurisdiction_id)
    row = (await session.execute(query)).first()
    if row is None:
        # A private incident looks the same as one that does not exist.
        return _error(404, "Service request not found")
    return [_request(row[0], row[1])]
