"""The responsible office of an incident: a draft suggestion until an official chooses.

Every incident gets an office:

* an official's choice, if it is still in the municipality's table; a choice that is
  no longer listed is ignored and the reason says so;
* else the table's suggestion (category, road class, utility subtype); a category with
  no rule goes to the municipal office;
* a ward office is named for the ward whose boundary, in the incident's own
  municipality, contains the incident; if the municipality's wards are loaded and
  none contains it, the municipal office takes it (with no wards loaded, the ward
  office stays unnamed).
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.offices import (
    MUNICIPALITY,
    WARD_OFFICE,
    Office,
    OfficeTable,
    office_table,
    suggest_office,
    ward_office,
)
from app.domain.core_models import Municipality, Ward
from app.domain.gis_models import RoadSegment
from app.domain.models import Incident
from app.services.wards import ward_of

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
    unlisted = ""
    if incident.assigned_authority:
        chosen = table.get(incident.assigned_authority)
        if chosen is not None:
            if chosen.key == WARD_OFFICE:
                ward = await ward_of(session, incident)
                chosen = ward_office(table, ward.code) if ward else chosen
            return ResolvedOffice(chosen, CHOSEN, "Chosen by an official", table)
        unlisted = (
            f"The office an official chose ({incident.assigned_authority}) is no longer "
            "listed for this municipality. "
        )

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
    office, basis = suggestion.office, suggestion.basis
    if office.key == WARD_OFFICE:
        ward = await ward_of(session, incident)
        if ward is not None:
            office, basis = ward_office(table, ward.code), f"{basis}, in ward {ward.code}"
        elif await _has_wards(session, incident):
            # The municipality's wards are known and none contains it: the municipality decides.
            office = table.offices[MUNICIPALITY]
            basis = f"{basis}; no ward boundary of this municipality contains it"
    return ResolvedOffice(office, DRAFT, unlisted + basis, table)


async def _has_wards(session: AsyncSession, incident: Incident) -> bool:
    if incident.municipality_id is None:
        return False
    found = await session.scalar(
        select(Ward.id).where(Ward.municipality_id == incident.municipality_id).limit(1)
    )
    return found is not None
