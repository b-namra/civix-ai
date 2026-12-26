"""API contracts for official login, official road updates and live trips."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from app.application.routing_schemas import RouteCoordinate, RouteResponse
from app.domain.enums import (
    RoadUpdateCause,
    RoadUpdateDirection,
    RoadUpdateKind,
    RoadUpdateStatus,
    Vehicle,
)

# ------------------------------------------------------------------ login


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class RegisterRequest(BaseModel):
    """A citizen signing up. There is no role field: the server always makes a CITIZEN."""

    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(min_length=10, max_length=256)
    #: Optional when the server has DEFAULT_MUNICIPALITY_CODE (as in the demo).
    municipality_code: str | None = Field(default=None, min_length=1, max_length=64)
    display_name: str | None = Field(default=None, max_length=255)


class OfficialResponse(BaseModel):
    username: str
    display_name: str | None
    role: str
    municipality_id: UUID | None
    municipality_name: str | None
    session_expires_at: datetime
    #: Ward codes the account is limited to (when ``ward_access`` is ``WARDS``).
    ward_codes: list[str] = Field(default_factory=list)
    #: ``WARDS``: limited to ``ward_codes``. ``MUNICIPALITY``: its whole municipality.
    ward_access: str = "MUNICIPALITY"
    #: Limited to wards with none left: it can sign in but not act until an admin
    #: sets new wards.
    needs_wards: bool = False


class LoginResponse(BaseModel):
    token: str
    token_type: str = "bearer"
    expires_at: datetime
    official: OfficialResponse


# ------------------------------------------------------------------ road updates


class SegmentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stretch_id: str = Field(min_length=1, max_length=128)
    #: BOTH, or one direction along the stretch's stored geometry. For ONE_WAY
    #: this is the direction that stays open.
    direction: RoadUpdateDirection = RoadUpdateDirection.BOTH
    #: Only this part of the stretch (metres from its first point). Leave both out for all of it.
    from_m: float | None = Field(default=None, ge=0)
    to_m: float | None = Field(default=None, ge=0)


class RoadUpdateCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: RoadUpdateKind
    cause: RoadUpdateCause
    segments: list[SegmentIn] = Field(min_length=1, max_length=300)
    allowed_vehicles: list[Vehicle] = Field(default_factory=list)
    slowdown_factor: float | None = Field(default=None, ge=1.1, le=10)
    starts_at: AwareDatetime | None = None
    expected_end_at: AwareDatetime | None = None
    note: str | None = Field(default=None, max_length=1000)
    #: Only for system administrators; everyone else works in their own municipality.
    municipality_id: UUID | None = None
    #: Set after the official has confirmed a selection longer than 1 km.
    confirm_long: bool = False


class RoadUpdateEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int
    kind: RoadUpdateKind | None = None
    cause: RoadUpdateCause | None = None
    segments: list[SegmentIn] | None = Field(default=None, min_length=1, max_length=300)
    allowed_vehicles: list[Vehicle] | None = None
    slowdown_factor: float | None = Field(default=None, ge=1.1, le=10)
    starts_at: AwareDatetime | None = None
    expected_end_at: AwareDatetime | None = None
    note: str | None = Field(default=None, max_length=1000)
    reason: str | None = Field(default=None, max_length=1000)
    confirm_long: bool = False


class RoadUpdateEnd(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int
    reason: str | None = Field(default=None, max_length=1000)


class RoadUpdateExtend(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int
    expected_end_at: AwareDatetime
    reason: str | None = Field(default=None, max_length=1000)


class RoadUpdateResponse(BaseModel):
    """Full update, for officials of the same municipality."""

    id: UUID
    municipality_id: UUID
    kind: RoadUpdateKind
    cause: RoadUpdateCause
    status: RoadUpdateStatus
    segments: list[SegmentIn]
    allowed_vehicles: list[Vehicle]
    slowdown_factor: float | None
    starts_at: datetime
    expected_end_at: datetime | None
    ended_at: datetime | None
    note: str | None
    road_names: list[str]
    geometry: dict[str, Any]
    created_by: str | None
    updated_by: str | None
    created_at: datetime
    updated_at: datetime
    version: int
    on_current_map: bool
    #: Metres of road covered (parts count only the selected part).
    length_m: float = 0.0
    #: An "until reopened" update that has been in force for more than 24 hours.
    reminder_due: bool = False


class PublicRoadUpdate(BaseModel):
    """What anyone may see. No names of officials and no internal notes."""

    id: UUID
    kind: RoadUpdateKind
    cause: RoadUpdateCause
    status: RoadUpdateStatus
    road_names: list[str]
    allowed_vehicles: list[Vehicle]
    slowdown_factor: float | None
    starts_at: datetime
    expected_end_at: datetime | None
    updated_at: datetime
    geometry: dict[str, Any]


class SelectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    point: RouteCoordinate | None = None
    #: Two clicks: every whole stretch on the road path between them.
    start: RouteCoordinate | None = None
    end: RouteCoordinate | None = None
    #: With start and end: select only the part between the two points (not whole stretches).
    span: bool = False
    #: Which road to take when the two points can be joined in more than one way.
    alternative: int = Field(default=0, ge=0, le=5)
    #: With span: cut the selection back, or carry it on along the road, to this length.
    length_m: float | None = Field(default=None, gt=0, le=5000)


class SelectResponse(BaseModel):
    stretches: list[dict[str, Any]]
    total_length_m: float
    note: str
    #: For a part selection: the choices of road, the snapped end points, "towards" names.
    detail: dict[str, Any] | None = None


# ------------------------------------------------------------------ live trips


class PositionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class ProposalAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    proposal_id: str = Field(min_length=1, max_length=64)


class ProposalResponse(BaseModel):
    id: str
    kind: str
    message: str
    created_at: datetime
    blockage: dict[str, Any] | None
    old_eta: datetime | None
    new_eta: datetime | None
    old_remaining_s: float | None
    new_remaining_s: float | None
    saving_s: float | None
    retry_after: datetime | None
    route: RouteResponse | None


class TripStatus(BaseModel):
    trip_id: str
    revision: int
    #: OK, BLOCKED_AHEAD (current route can't be driven) or NO_ROUTE.
    state: str
    route_id: str
    progress_s: float
    remaining_s: float
    eta: datetime
    blockage: dict[str, Any] | None
    proposal: ProposalResponse | None
    checked_at: datetime | None
    check_ms: float
    route: RouteResponse | None = None
    off_route_m: float | None = None
