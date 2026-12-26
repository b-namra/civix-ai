"""Search places and road names imported from OpenStreetMap."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.config import settings
from app.infrastructure.database import get_db
from app.places.describe import MAX_POINTS, describe_points
from app.places.search import PlaceHit, nearest_place, place_count, search_places
from app.roadevidence.reporting import (
    RateLimiter,
    RateLimiterUnavailable,
    client_address,
    get_report_limiter,
    keyed_hash,
)
from app.security.auth import optional_principal
from app.security.rbac import Principal

router = APIRouter(tags=["places"])


class PlaceResponse(BaseModel):
    id: str
    name: str
    #: The other-language name, shown under the main one (Nepali under English).
    secondary_name: str | None
    kind: str
    label: str
    lat: float
    lon: float
    distance_m: float | None


class PlaceStatus(BaseModel):
    places: int
    import_version: str | None
    osm_base: datetime | None
    attribution: str = "© OpenStreetMap contributors (ODbL)"


def _response(hit: PlaceHit) -> PlaceResponse:
    secondary = hit.name_ne if hit.name_ne and hit.name_ne != hit.name else None
    if secondary is None and hit.name_en and hit.name_en != hit.name:
        secondary = hit.name_en
    return PlaceResponse(
        id=hit.id,
        name=hit.name,
        secondary_name=secondary,
        kind=hit.kind,
        label=hit.label,
        lat=hit.lat,
        lon=hit.lon,
        distance_m=None if hit.distance_m is None else round(hit.distance_m),
    )


@router.get("/places/search", response_model=list[PlaceResponse])
async def places_search(
    q: str = Query(min_length=1, max_length=80),
    lat: float | None = Query(default=None, ge=26.0, le=31.0),
    lon: float | None = Query(default=None, ge=79.0, le=89.0),
    limit: int = Query(default=8, ge=1, le=20),
    db: AsyncSession = Depends(get_db),
) -> list[PlaceResponse]:
    near = (lat, lon) if lat is not None and lon is not None else None
    return [_response(hit) for hit in await search_places(db, q, near=near, limit=limit)]


@router.get("/places/nearest", response_model=PlaceResponse | None)
async def places_nearest(
    lat: float = Query(ge=26.0, le=31.0),
    lon: float = Query(ge=79.0, le=89.0),
    db: AsyncSession = Depends(get_db),
) -> PlaceResponse | None:
    hit = await nearest_place(db, lat, lon)
    return _response(hit) if hit else None


@router.get("/places/status", response_model=PlaceStatus)
async def places_status(db: AsyncSession = Depends(get_db)) -> PlaceStatus:
    count, version, base = await place_count(db)
    return PlaceStatus(places=count, import_version=version, osm_base=base)


class DescribePoint(BaseModel):
    lat: float = Field(ge=26.0, le=31.0)
    lon: float = Field(ge=79.0, le=89.0)


class DescribeRequest(BaseModel):
    points: list[DescribePoint] = Field(min_length=1, max_length=MAX_POINTS)


async def _check_describe_limit(
    request: Request, principal: Principal | None, limiter: RateLimiter, points: int
) -> None:
    """Count points, not calls: a call's cost grows with its points."""
    if principal is not None:
        key = f"describe:acct:{principal.user_id}"
        limit = settings.places_describe_points_per_account
    else:
        key = f"describe:addr:{keyed_hash(client_address(request), 'describe') or 'unknown'}"
        limit = settings.places_describe_points_per_address
    try:
        retry = await limiter.hit(key, limit, settings.places_describe_window_seconds, points)
    except RateLimiterUnavailable as exc:  # fail closed, like the other limits
        raise HTTPException(
            status_code=503,
            detail={
                "code": "PLACES_UNAVAILABLE",
                "message": "Place names are unavailable for a moment. Try again shortly.",
            },
        ) from exc
    if retry is not None:
        raise HTTPException(
            status_code=429,
            detail={"code": "RATE_LIMITED", "message": "Too many place lookups. Try again later."},
            headers={"Retry-After": str(retry)},
        )


@router.post("/places/describe")
async def places_describe(
    body: DescribeRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    principal: Principal | None = Depends(optional_principal),
    limiter: RateLimiter = Depends(get_report_limiter),
) -> list[dict[str, object]]:
    """Where each point is: its road, else the nearest named road, municipality and ward.

    Names come only from the imported map. ``name_ne`` is present only when the map has it.
    At most ``MAX_POINTS`` points a call (422 past it). Points are counted per signed-in
    account, or per network address when signed out (429 ``RATE_LIMITED`` with
    ``Retry-After``; 503 ``PLACES_UNAVAILABLE`` if the counter can't be reached).
    """
    await _check_describe_limit(request, principal, limiter, len(body.points))
    found = await describe_points(db, [(p.lat, p.lon) for p in body.points])
    return [
        {
            "road": None if d.road is None else vars(d.road),
            "near_road": None if d.near_road is None else vars(d.near_road),
            "municipality": d.municipality,
            "ward": d.ward,
        }
        for d in found
    ]
