"""The signed-in person's own account: profile, notification settings, saved places,
a copy of their data, and erasing the account."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, time, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.account import preferences
from app.account.erase import erase, export
from app.account.models import SavedPlace, UserPreferences
from app.boundaries.placement import is_served
from app.domain.core_models import Municipality, User
from app.domain.enums import UserRole
from app.domain.models import OfficialCredential
from app.infrastructure.config import settings
from app.infrastructure.database import get_db
from app.security.auth import get_principal
from app.security.passwords import verify_password
from app.security.rbac import Principal

router = APIRouter(tags=["me"])

MAX_PLACES = 20
ERASE_CONFIRMATION = "DELETE MY ACCOUNT"
_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


async def _user(db: AsyncSession, principal: Principal) -> User:
    user = await db.get(User, principal.user_id)
    if user is None or not user.is_active:
        raise HTTPException(401, detail="Sign in again")
    return user


async def _profile(db: AsyncSession, user: User) -> dict[str, Any]:
    municipality = (
        await db.get(Municipality, user.municipality_id) if user.municipality_id else None
    )
    return {
        "id": str(user.id),
        "role": user.role.value,
        "display_name": user.display_name,
        "municipality": (
            {"code": municipality.code, "name": municipality.name} if municipality else None
        ),
        "created_at": user.created_at,
        "notification_settings": preferences.view(await db.get(UserPreferences, user.id)),
    }


@router.get("/me")
async def get_me(
    db: AsyncSession = Depends(get_db), principal: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return await _profile(db, await _user(db, principal))


class ProfileChange(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=80)
    language: Literal["en", "ne"] | None = None
    #: A citizen may move to another municipality (its code from GET /municipalities).
    municipality_code: str | None = Field(default=None, max_length=64)


@router.patch("/me")
async def change_me(
    payload: ProfileChange,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    user = await _user(db, principal)
    if payload.display_name is not None:
        user.display_name = payload.display_name.strip()
    if payload.municipality_code is not None:
        if user.role is not UserRole.CITIZEN:
            raise HTTPException(403, detail="Staff municipalities are set by an administrator")
        municipality = (
            await db.execute(
                select(Municipality).where(Municipality.code == payload.municipality_code)
            )
        ).scalar_one_or_none()
        if municipality is None or not await is_served(db, municipality):
            raise HTTPException(422, detail="Unknown municipality code")
        user.municipality_id = municipality.id
    if payload.language is not None:
        row = await _settings_row(db, user.id)
        row.language = payload.language
        row.updated_at = datetime.now(UTC)
    await db.commit()
    return await _profile(db, user)


async def _settings_row(db: AsyncSession, user_id: uuid.UUID) -> UserPreferences:
    row = await db.get(UserPreferences, user_id)
    if row is None:
        row = UserPreferences(user_id=user_id, updated_at=datetime.now(UTC), **preferences.DEFAULTS)
        db.add(row)
    return row


class QuietHours(BaseModel):
    start: str = Field(description="HH:MM, local time")
    end: str = Field(description="HH:MM, local time; may be earlier than start (over midnight)")
    allow_official: bool = True

    @field_validator("start", "end")
    @classmethod
    def _clock(cls, value: str) -> str:
        if not _HHMM.match(value):
            raise ValueError("Use HH:MM, 24-hour")
        return value


class AlertKinds(BaseModel):
    road_reports: bool = True
    official: bool = True
    rain: bool = True
    report_updates: bool = True


class NotificationSettings(BaseModel):
    language: Literal["en", "ne"] = "en"
    push_enabled: bool = True
    alerts: AlertKinds = Field(default_factory=AlertKinds)
    quiet_hours: QuietHours | None = None
    timezone: str = Field(default="Asia/Kathmandu", max_length=64)

    @field_validator("timezone")
    @classmethod
    def _zone(cls, value: str) -> str:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("Unknown time zone") from exc
        return value


@router.get("/me/notification-settings")
async def get_settings(
    db: AsyncSession = Depends(get_db), principal: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return preferences.view(await db.get(UserPreferences, principal.user_id))


@router.put("/me/notification-settings")
async def put_settings(
    payload: NotificationSettings,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    """Replace the settings. Quiet hours keep push off (alerts still show in the app),
    except official alerts when ``allow_official`` is true."""
    row = await _settings_row(db, (await _user(db, principal)).id)
    row.language = payload.language
    row.push_enabled = payload.push_enabled
    row.road_reports = payload.alerts.road_reports
    row.official = payload.alerts.official
    row.rain = payload.alerts.rain
    row.report_updates = payload.alerts.report_updates
    quiet = payload.quiet_hours
    row.quiet_start = time.fromisoformat(quiet.start) if quiet else None
    row.quiet_end = time.fromisoformat(quiet.end) if quiet else None
    row.quiet_allows_official = quiet.allow_official if quiet else True
    row.timezone = payload.timezone
    row.updated_at = datetime.now(UTC)
    await db.commit()
    return preferences.view(row)


class PlaceIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    kind: Literal["HOME", "WORK", "OTHER"] = "OTHER"
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    address: str | None = Field(default=None, max_length=255)


class PlaceChange(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    kind: Literal["HOME", "WORK", "OTHER"] | None = None
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)
    address: str | None = Field(default=None, max_length=255)


def _place(place: SavedPlace) -> dict[str, Any]:
    return {
        "id": str(place.id),
        "name": place.name,
        "kind": place.kind,
        "lat": place.latitude,
        "lon": place.longitude,
        "address": place.address,
        "updated_at": place.updated_at,
    }


@router.get("/me/places")
async def list_places(
    db: AsyncSession = Depends(get_db), principal: Principal = Depends(get_principal)
) -> list[dict[str, Any]]:
    rows = await db.execute(
        select(SavedPlace)
        .where(SavedPlace.user_id == principal.user_id)
        .order_by(SavedPlace.kind, SavedPlace.name)
    )
    return [_place(p) for p in rows.scalars()]


@router.post("/me/places", status_code=201)
async def add_place(
    payload: PlaceIn,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    user = await _user(db, principal)
    count = await db.scalar(
        select(func.count()).select_from(SavedPlace).where(SavedPlace.user_id == user.id)
    )
    if (count or 0) >= MAX_PLACES:
        raise HTTPException(409, detail=f"At most {MAX_PLACES} saved places")
    now = datetime.now(UTC)
    place = SavedPlace(
        id=uuid.uuid4(),
        user_id=user.id,
        name=payload.name.strip(),
        kind=payload.kind,
        latitude=payload.lat,
        longitude=payload.lon,
        address=payload.address,
        created_at=now,
        updated_at=now,
    )
    db.add(place)
    await db.commit()
    return _place(place)


async def _own_place(db: AsyncSession, principal: Principal, place_id: uuid.UUID) -> SavedPlace:
    place = await db.get(SavedPlace, place_id)
    if place is None or place.user_id != principal.user_id:
        raise HTTPException(404, detail="Saved place not found")
    return place


@router.patch("/me/places/{place_id}")
async def change_place(
    place_id: uuid.UUID,
    payload: PlaceChange,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    place = await _own_place(db, principal, place_id)
    for field, column in (
        ("name", "name"),
        ("kind", "kind"),
        ("lat", "latitude"),
        ("lon", "longitude"),
        ("address", "address"),
    ):
        value = getattr(payload, field)
        if value is not None:
            setattr(place, column, value.strip() if isinstance(value, str) else value)
    place.updated_at = datetime.now(UTC)
    await db.commit()
    return _place(place)


@router.delete("/me/places/{place_id}", status_code=204)
async def remove_place(
    place_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(get_principal),
) -> Response:
    place = await _own_place(db, principal, place_id)
    await db.delete(place)
    await db.commit()
    return Response(status_code=204)


@router.get("/me/export")
async def export_me(
    db: AsyncSession = Depends(get_db), principal: Principal = Depends(get_principal)
) -> dict[str, Any]:
    """A copy of everything kept about the signed-in person."""
    return await export(db, await _user(db, principal))


class EraseRequest(BaseModel):
    password: str = Field(min_length=1, max_length=256)
    confirm: str = Field(description=f'Exactly "{ERASE_CONFIRMATION}"')


@router.delete("/me")
async def erase_me(
    payload: EraseRequest,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    """Erase the signed-in citizen's account. Their reports stay for the city's records,
    without anything that points to them; photos are deleted unless a live incident
    needs them as evidence. Signs out everywhere. Can't be undone."""
    user = await _user(db, principal)
    if user.role is not UserRole.CITIZEN:
        raise HTTPException(403, detail="A staff account is removed by an administrator")
    if payload.confirm != ERASE_CONFIRMATION:
        raise HTTPException(422, detail=f'Type "{ERASE_CONFIRMATION}" to confirm')
    credential = await db.get(OfficialCredential, user.id)
    if credential is None:
        raise HTTPException(403, detail="The password is not right")
    # Wrong passwords count toward the same lockout as signing in, so a stolen session
    # can't be used to guess the password here.
    now = datetime.now(UTC)
    if credential.locked_until is not None and credential.locked_until > now:
        raise HTTPException(
            429, detail={"code": "TOO_MANY_ATTEMPTS", "message": "Try again later."}
        )
    if not verify_password(payload.password, credential.password_hash):
        credential.failed_attempts += 1
        if credential.failed_attempts >= settings.official_login_max_failures:
            credential.locked_until = now + timedelta(
                minutes=settings.official_login_lockout_minutes
            )
            credential.failed_attempts = 0
        await db.commit()
        raise HTTPException(403, detail="The password is not right")
    counts = await erase(db, user)
    await db.commit()
    return {"erased": True, **counts}
