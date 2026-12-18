"""API contracts for official login, official road updates and live trips."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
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
    #: ``MOBILE`` for the phone app. Only changes how long a citizen stays signed in.
    client: Literal["WEB", "MOBILE"] = "WEB"


class RegisterRequest(BaseModel):
    """Citizen sign-up. There is no field for a role: sign-up only makes citizens."""

    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(min_length=10, max_length=256)
    display_name: str | None = Field(default=None, max_length=255)
    client: Literal["WEB", "MOBILE"] = "WEB"


class AccountResponse(BaseModel):
    username: str
    display_name: str | None
    role: str
    is_official: bool
    municipality_id: UUID | None
    municipality_name: str | None
    session_expires_at: datetime
    client: str


class AccountLoginResponse(BaseModel):
    token: str
    token_type: str = "bearer"
    expires_at: datetime
    account: AccountResponse


class OfficialResponse(BaseModel):
    username: str
    display_name: str | None
    role: str
    municipality_id: UUID | None
    municipality_name: str | None
    session_expires_at: datetime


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


class SelectResponse(BaseModel):
    stretches: list[dict[str, Any]]
    total_length_m: float
    note: str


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
