"""The responsible office of an incident: a draft suggestion until an official chooses."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.application.offices import Office, OfficeTable, office_table, suggest_office
from app.domain.core_models import Municipality
from app.domain.gis_models import RoadSegment
from app.domain.models import Incident

CHOSEN = "CHOSEN_BY_OFFICIAL"
DRAFT = "DRAFT_SUGGESTION"


@dataclass(frozen=True)
class ResolvedOffice:
    office: Office
    status: str
    basis: str
    table: OfficeTable

    @property
    def draft(self) -> bool:
        return self.status == DRAFT


async def resolve_office(session: AsyncSession, incident: Incident) -> ResolvedOffice:
    """The office an official chose, or else the table's draft suggestion."""
    municipality = (
        await session.get(Municipality, incident.municipality_id)
        if incident.municipality_id
        else None
    )
    table = office_table(municipality.configuration if municipality else None)
    chosen = table.get(incident.assigned_authority)
    if chosen is not None:
        return ResolvedOffice(chosen, CHOSEN, "Chosen by an official", table)

    road = (
        await session.get(RoadSegment, incident.road_segment_id)
        if incident.road_segment_id
        else None
    )
    suggestion = suggest_office(
        table,
        category=incident.canonical_category,
        subtype=incident.subtype,
        road_class=road.road_class if road else None,
    )
    return ResolvedOffice(suggestion.office, DRAFT, suggestion.basis, table)
