"""Link a citizen's GPS report to the road stretch it is about.

A report or observation carries a latitude and longitude. The nearest mapped
road stretch within ``Params.report_snap_max_m`` is the one it is about; if no
road is that close, the report is stored unlinked and the answer says why.

The road status shown to the person who reported is one of four words, from the
rules' status for that stretch:

=================  ==================
rules status       road_status
=================  ==================
CLOSED             ``closed``
LIKELY_BLOCKED     ``likely_blocked``
CAUTION            ``caution``
OPEN, UNKNOWN      ``ok``
=================  ==================
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from app.domain.enums import IncidentCategory, RoadCondition
from app.roadevidence.rules import Assessment, Params, Status
from app.routing.engine import RoutingError
from app.routing.types import RoutePoint

if TYPE_CHECKING:
    from app.routing.service import RoutingService


class LinkReason(StrEnum):
    LINKED = "LINKED"
    NO_ROAD_WITHIN_RANGE = "NO_ROAD_WITHIN_RANGE"
    NO_ROAD_MAP = "NO_ROAD_MAP"


@dataclass(frozen=True)
class RoadLink:
    road_stretch_id: str | None
    distance_m: float | None
    reason: LinkReason
    max_m: float

    @property
    def linked(self) -> bool:
        return self.road_stretch_id is not None

    def message(self) -> str:
        if self.reason is LinkReason.LINKED:
            return f"Linked to the road {self.distance_m:.0f} m from the report."
        if self.reason is LinkReason.NO_ROAD_WITHIN_RANGE:
            return (
                f"No mapped road within {self.max_m:.0f} m, so the report is stored but not "
                "linked to a road."
            )
        return "No road map is loaded, so the report is stored but not linked to a road."


ROAD_STATUS = {
    Status.CLOSED: "closed",
    Status.LIKELY_BLOCKED: "likely_blocked",
    Status.CAUTION: "caution",
    Status.OPEN: "ok",
    Status.UNKNOWN: "ok",
}


def road_status(assessment: Assessment | None) -> str | None:
    return None if assessment is None else ROAD_STATUS[assessment.status]


#: What a civic report of each category says about the road it is on. UNCALIBRATED.
#: Categories with no entry (dumping, utilities, other) say nothing about passing.
CATEGORY_CONDITION: dict[IncidentCategory, RoadCondition] = {
    IncidentCategory.ROAD_OBSTRUCTION: RoadCondition.IMPASSABLE,
    IncidentCategory.FALLEN_TREE: RoadCondition.IMPASSABLE,
    IncidentCategory.LANDSLIDE: RoadCondition.IMPASSABLE,
    IncidentCategory.FLOOD: RoadCondition.DANGEROUS,
    IncidentCategory.SINKHOLE: RoadCondition.DANGEROUS,
    IncidentCategory.WATERLOGGING: RoadCondition.DIFFICULT,
    IncidentCategory.ROAD_DAMAGE: RoadCondition.DIFFICULT,
    IncidentCategory.POTHOLE: RoadCondition.DIFFICULT,
    IncidentCategory.CONSTRUCTION_DISRUPTION: RoadCondition.DIFFICULT,
}


def condition_for(
    category: IncidentCategory | None, stated: RoadCondition | None
) -> RoadCondition | None:
    """The road condition a civic report claims: the one stated, else its category's."""
    if stated is not None:
        return stated
    return None if category is None else CATEGORY_CONDITION.get(category)


async def link_point(
    service: RoutingService, latitude: float, longitude: float, params: Params
) -> RoadLink:
    """The nearest road stretch within ``params.report_snap_max_m`` of the point."""
    try:
        network = await service.network()
    except (RoutingError, AttributeError):  # no map imported, or the demo engine
        return RoadLink(None, None, LinkReason.NO_ROAD_MAP, params.report_snap_max_m)
    if not hasattr(network, "snap_any"):  # the demo engine has no real road map
        return RoadLink(None, None, LinkReason.NO_ROAD_MAP, params.report_snap_max_m)
    try:
        snap = network.snap_any(RoutePoint(latitude, longitude))
    except RoutingError:
        return RoadLink(None, None, LinkReason.NO_ROAD_WITHIN_RANGE, params.report_snap_max_m)
    if snap.distance_m > params.report_snap_max_m:
        return RoadLink(None, None, LinkReason.NO_ROAD_WITHIN_RANGE, params.report_snap_max_m)
    stretch = network.stretches[snap.stretch].id
    return RoadLink(stretch, snap.distance_m, LinkReason.LINKED, params.report_snap_max_m)


async def current_status(service: RoutingService, stretch_id: str | None) -> str | None:
    """The road status of a stretch now, with official updates loaded first."""
    if stretch_id is None:
        return None
    with contextlib.suppress(RoutingError):
        await service.conditions()  # loads official updates, which decide first
    return road_status(await service.evidence_board.assess(stretch_id, store=False))


async def road_verdict(service: RoutingService, stretch_id: str) -> dict[str, Any]:
    """The road's verdict now, as the citizen app reads it (``status`` plus ``label``)."""
    with contextlib.suppress(RoutingError):
        await service.conditions()
    result = await service.evidence_board.assess(stretch_id, store=False)
    return {
        "status": result.status.value,
        "label": ROAD_STATUS[result.status],
        "confidence": round(result.confidence, 3),
        "reasons": [reason.code for reason in result.reasons],
    }
