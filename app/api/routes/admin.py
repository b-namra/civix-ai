"""The administrator's API: staff and roles, offices, service targets, wards, rules, audit.

Only a SYSTEM_ADMIN can use it, and every change is audit-logged.

* Staff: ``GET/POST /admin/staff``, ``PATCH /admin/staff/{id}``,
  ``POST /admin/staff/{id}/reset-password``. A new account and a reset get a one-time
  temporary password in the answer; it is never stored or logged in plain text.
  Deactivating or resetting ends the person's sessions.
* Municipalities: ``GET /admin/municipalities``, ``GET/PUT .../{code}/offices``,
  ``GET/PUT .../{code}/sla``, ``GET .../{code}/wards``, and
  ``POST /admin/boundaries/import`` (GeoJSON).
* Rules: ``GET /admin/rules``, ``PUT /admin/rules``, ``GET /admin/rules/history``.
* Audit: ``GET /admin/audit`` (``format=csv`` too).
"""

from __future__ import annotations

import csv
import io
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.csv_safe import cell
from app.application.offices import office_table
from app.boundaries.loader import BoundaryError, geojson_areas, load
from app.domain.core_models import AuditLog, Municipality, StaffWard, User, Ward
from app.domain.enums import IncidentCategory, UserRole
from app.domain.models import OfficialCredential, OfficialSession, RoadUpdate, RoadUpdateEvent
from app.infrastructure.database import get_db
from app.roadevidence import rule_store
from app.routing.service import get_routing_service
from app.security.admin import create_official
from app.security.auth import get_principal
from app.security.passwords import hash_password
from app.security.rbac import Principal, staff_only
from app.security.sessions import OFFICIAL_ROLES, UsernameTaken
from app.staff import sla

router = APIRouter(prefix="/admin", tags=["admin"])


@staff_only
def _admin(principal: Principal = Depends(get_principal)) -> Principal:
    if principal.role is not UserRole.SYSTEM_ADMIN:
        raise HTTPException(status_code=403, detail="Administrators only")
    return principal


def _audit(
    db: AsyncSession,
    principal: Principal,
    action: str,
    resource_type: str,
    resource_id: str,
    *,
    previous: dict[str, Any] | None = None,
    new: dict[str, Any] | None = None,
    reason: str | None = None,
    municipality_id: uuid.UUID | None = None,
) -> None:
    db.add(
        AuditLog(
            actor_user_id=principal.user_id,
            municipality_id=municipality_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            previous_value=previous,
            new_value=new,
            reason=reason,
        )
    )


async def _municipality(db: AsyncSession, code: str) -> Municipality:
    row = (await db.scalars(select(Municipality).where(Municipality.code == code))).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Unknown municipality")
    return row


def _temporary_password() -> str:
    return secrets.token_urlsafe(12)


def _ward_order(ward: Ward) -> tuple[int, str]:
    return (len(ward.code), ward.code)


async def _staff_wards(db: AsyncSession, user_id: uuid.UUID) -> list[Ward]:
    rows = await db.scalars(
        select(Ward)
        .join(StaffWard, StaffWard.ward_id == Ward.id)
        .where(StaffWard.user_id == user_id)
    )
    return sorted(rows.all(), key=_ward_order)


async def _set_staff_wards(db: AsyncSession, user: User, codes: list[str]) -> list[str]:
    """Replace the account's wards; every code must be a ward of its municipality."""
    wanted = sorted({c.strip() for c in codes if c.strip()}, key=lambda c: (len(c), c))
    if wanted and user.role is UserRole.SYSTEM_ADMIN:
        raise HTTPException(status_code=422, detail="Administrators can't be limited to wards")
    if wanted and user.municipality_id is None:
        raise HTTPException(status_code=422, detail="Wards need a municipality")
    found: list[Ward] = []
    if wanted:
        found = list(
            (
                await db.scalars(
                    select(Ward).where(
                        Ward.municipality_id == user.municipality_id, Ward.code.in_(wanted)
                    )
                )
            ).all()
        )
        missing = sorted(set(wanted) - {w.code for w in found}, key=lambda c: (len(c), c))
        if missing:
            raise HTTPException(
                status_code=422,
                detail={"message": "Unknown ward in this municipality", "wards": missing},
            )
    await db.execute(delete(StaffWard).where(StaffWard.user_id == user.id))
    for ward in found:
        db.add(StaffWard(user_id=user.id, ward_id=ward.id))
    await db.flush()
    return [w.code for w in sorted(found, key=_ward_order)]


#: How an account's access is limited: to its wards, or its whole municipality.
WardAccess = Literal["WARDS", "MUNICIPALITY"]


def _access(user: User) -> WardAccess:
    return "WARDS" if user.ward_limited else "MUNICIPALITY"


def _resolve_access(
    user: User, requested: WardAccess | None, codes: list[str] | None
) -> WardAccess:
    """The access the account ends with. Wards imply WARDS; MUNICIPALITY takes none."""
    if requested == "MUNICIPALITY" and codes:
        raise HTTPException(
            status_code=422, detail="A municipality-wide account can't also have wards"
        )
    if user.role is UserRole.SYSTEM_ADMIN:
        if requested == "WARDS" or codes:
            raise HTTPException(status_code=422, detail="Administrators can't be limited to wards")
        return "MUNICIPALITY"  # administrators see everything
    if requested is not None:
        return requested
    if codes:
        return "WARDS"
    return _access(user)


def _audit_access_change(
    db: AsyncSession,
    principal: Principal,
    user: User,
    before: WardAccess,
    after: WardAccess,
    reason: str | None,
) -> None:
    """Widening an account to its whole municipality is logged on its own line."""
    if before == "WARDS" and after == "MUNICIPALITY":
        _audit(
            db,
            principal,
            "admin.staff.make_municipality_wide",
            "user",
            str(user.id),
            previous={"ward_access": before},
            new={"ward_access": after},
            reason=reason,
            municipality_id=user.municipality_id,
        )


async def _review_note(db: AsyncSession, user_id: uuid.UUID) -> str | None:
    """The migration's note on an account it couldn't classify, until an admin edits it."""
    latest = (
        await db.execute(
            select(AuditLog.action, AuditLog.new_value)
            .where(
                AuditLog.resource_type == "user",
                AuditLog.resource_id == str(user_id),
                AuditLog.action.in_(
                    (
                        "migration.ward_access.review",
                        "admin.staff.create",
                        "admin.staff.edit",
                    )
                ),
            )
            .order_by(AuditLog.created_at.desc())
            .limit(1)
        )
    ).first()
    if latest is None or latest.action != "migration.ward_access.review":
        return None
    return str((latest.new_value or {}).get("reason") or "UNKNOWN")


# ------------------------------------------------------------------ staff


class StaffCreate(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    role: UserRole
    municipality_code: str | None = Field(default=None, max_length=64)
    display_name: str | None = Field(default=None, max_length=120)
    #: Limit the account to these wards (codes) of its municipality.
    ward_codes: list[str] | None = Field(default=None, max_length=64)
    #: ``WARDS`` or ``MUNICIPALITY``. Defaults to ``WARDS`` when ward codes are given,
    #: else ``MUNICIPALITY``. ``WARDS`` with no codes makes an account that can't act
    #: until its wards are set.
    ward_access: WardAccess | None = None


class StaffEdit(BaseModel):
    role: UserRole | None = None
    municipality_code: str | None = Field(default=None, max_length=64)
    display_name: str | None = Field(default=None, max_length=120)
    #: Replace the account's wards. Giving wards makes the account ward-limited. ``[]``
    #: removes them but keeps a ward-limited account limited (it then can't act).
    ward_codes: list[str] | None = Field(default=None, max_length=64)
    #: ``MUNICIPALITY`` makes the account cover its whole municipality (logged as
    #: ``admin.staff.make_municipality_wide``); ``WARDS`` limits it to its wards.
    ward_access: WardAccess | None = None
    active: bool | None = None
    reason: str | None = Field(default=None, max_length=500)


async def _staff_view(
    db: AsyncSession, user: User, credential: OfficialCredential | None
) -> dict[str, Any]:
    municipality = (
        await db.get(Municipality, user.municipality_id) if user.municipality_id else None
    )
    last = await db.scalar(
        select(func.max(OfficialSession.created_at)).where(OfficialSession.user_id == user.id)
    )
    wards = await _staff_wards(db, user.id)
    limited = bool(user.ward_limited) and user.role is not UserRole.SYSTEM_ADMIN
    return {
        "id": str(user.id),
        "username": credential.username if credential else None,
        "display_name": user.display_name,
        "role": user.role.value,
        "municipality": {"code": municipality.code, "name": municipality.name}
        if municipality
        else None,
        "active": user.is_active,
        "wards": [{"code": w.code, "name": w.name, "name_ne": w.name_ne} for w in wards],
        "ward_access": "WARDS" if limited else "MUNICIPALITY",
        #: Limited to wards with none left: it can't act until an admin sets wards.
        "needs_wards": limited and not wards,
        #: Set when the ward-access migration couldn't classify the account; cleared by
        #: the next edit.
        "ward_access_review": await _review_note(db, user.id),
        "locked_until": credential.locked_until if credential else None,
        "last_sign_in_at": last,
        "created_at": user.created_at,
    }


@router.get("/staff")
async def list_staff(
    role: UserRole | None = None,
    municipality_code: str | None = Query(default=None, max_length=64),
    active: bool | None = None,
    limit: int = Query(default=200, ge=1, le=1000),
    db: AsyncSession = Depends(get_db),
    _: Principal = Depends(_admin),
) -> list[dict[str, Any]]:
    query = (
        select(User, OfficialCredential)
        .outerjoin(OfficialCredential, OfficialCredential.user_id == User.id)
        .where(User.role.in_(sorted(OFFICIAL_ROLES)))
        .order_by(User.created_at)
        .limit(limit)
    )
    if role is not None:
        query = query.where(User.role == role)
    if active is not None:
        query = query.where(User.is_active.is_(active))
    if municipality_code:
        query = query.where(User.municipality_id == (await _municipality(db, municipality_code)).id)
    return [await _staff_view(db, u, c) for u, c in (await db.execute(query)).all()]


@router.post("/staff", status_code=201)
async def create_staff(
    payload: StaffCreate,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(_admin),
) -> dict[str, Any]:
    password = _temporary_password()
    try:
        user_id = await create_official(
            db,
            username=payload.username,
            password=password,
            role=payload.role,
            municipality_code=payload.municipality_code,
            display_name=payload.display_name,
        )
    except UsernameTaken as exc:
        raise HTTPException(status_code=409, detail="That username is taken") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    user = await db.get(User, user_id)
    credential = await db.get(OfficialCredential, user_id)
    assert user is not None
    access = _resolve_access(user, payload.ward_access, payload.ward_codes)
    ward_codes = await _set_staff_wards(db, user, payload.ward_codes or [])
    user.ward_limited = access == "WARDS"
    _audit(
        db,
        principal,
        "admin.staff.create",
        "user",
        str(user_id),
        new={
            "role": payload.role.value,
            "municipality_code": payload.municipality_code,
            "ward_codes": ward_codes,
            "ward_access": access,
        },
        municipality_id=user.municipality_id,
    )
    await db.commit()
    return {**(await _staff_view(db, user, credential)), "temporary_password": password}


@router.patch("/staff/{user_id}")
async def edit_staff(
    user_id: uuid.UUID,
    payload: StaffEdit,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(_admin),
) -> dict[str, Any]:
    user = await db.get(User, user_id)
    if user is None or user.role not in OFFICIAL_ROLES:
        raise HTTPException(status_code=404, detail="Staff account not found")
    credential = await db.get(OfficialCredential, user_id)
    if user.id == principal.user_id and (
        payload.active is False or (payload.role is not None and payload.role is not user.role)
    ):
        raise HTTPException(
            status_code=409, detail="You can't change your own role or deactivate yourself"
        )
    ward_codes_before = [w.code for w in await _staff_wards(db, user.id)]
    access_before = _access(user)
    before = {
        "role": user.role.value,
        "municipality_id": str(user.municipality_id) if user.municipality_id else None,
        "active": user.is_active,
        "display_name": user.display_name,
        "ward_codes": ward_codes_before,
        "ward_access": access_before,
    }
    if payload.role is not None:
        if payload.role is UserRole.CITIZEN:
            raise HTTPException(status_code=422, detail="Staff can't be made citizens")
        user.role = payload.role
    moved = False
    if payload.municipality_code is not None:
        target = (await _municipality(db, payload.municipality_code)).id
        moved = target != user.municipality_id
        user.municipality_id = target
    if user.role is not UserRole.SYSTEM_ADMIN and user.municipality_id is None:
        raise HTTPException(status_code=422, detail="Municipal staff need a municipality")
    if payload.display_name is not None:
        user.display_name = payload.display_name
    if payload.active is not None:
        user.is_active = payload.active
        if not payload.active and credential is not None:
            credential.password_changed_at = datetime.now(UTC)  # ends every session
    access = _resolve_access(user, payload.ward_access, payload.ward_codes)
    if payload.ward_codes is not None:
        ward_codes = await _set_staff_wards(db, user, payload.ward_codes)
    elif moved or access == "MUNICIPALITY":
        # Wards belong to one municipality; a moved ward-limited account stays limited
        # and needs new wards. A municipality-wide account keeps no ward rows.
        ward_codes = await _set_staff_wards(db, user, [])
    else:
        ward_codes = ward_codes_before
    user.ward_limited = access == "WARDS"
    _audit_access_change(db, principal, user, access_before, access, payload.reason)
    after = {
        "role": user.role.value,
        "municipality_id": str(user.municipality_id) if user.municipality_id else None,
        "active": user.is_active,
        "display_name": user.display_name,
        "ward_codes": ward_codes,
        "ward_access": access,
    }
    _audit(
        db,
        principal,
        "admin.staff.edit",
        "user",
        str(user.id),
        previous=before,
        new=after,
        reason=payload.reason,
        municipality_id=user.municipality_id,
    )
    await db.commit()
    return await _staff_view(db, user, credential)


@router.post("/staff/{user_id}/reset-password")
async def reset_staff_password(
    user_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(_admin),
) -> dict[str, Any]:
    user = await db.get(User, user_id)
    credential = await db.get(OfficialCredential, user_id)
    if user is None or credential is None or user.role not in OFFICIAL_ROLES:
        raise HTTPException(status_code=404, detail="Staff account not found")
    password = _temporary_password()
    credential.password_hash = hash_password(password)
    credential.password_changed_at = datetime.now(UTC)  # ends every session
    credential.failed_attempts, credential.locked_until = 0, None
    _audit(
        db,
        principal,
        "admin.staff.reset_password",
        "user",
        str(user.id),
        municipality_id=user.municipality_id,
    )
    await db.commit()
    return {"id": str(user.id), "username": credential.username, "temporary_password": password}


# ------------------------------------------------------------------ municipalities


class OfficeName(BaseModel):
    name_en: str = Field(min_length=2, max_length=120)
    name_ne: str = Field(min_length=2, max_length=120)


class OfficesBody(BaseModel):
    offices: dict[str, OfficeName] = Field(default_factory=dict)
    categories: dict[str, str] = Field(default_factory=dict)
    road_classes: dict[str, str] = Field(default_factory=dict)
    reason: str | None = Field(default=None, max_length=500)


class SlaBody(BaseModel):
    hours: dict[str, dict[str, float]]
    reason: str | None = Field(default=None, max_length=500)


def _offices_view(configuration: dict[str, Any] | None) -> dict[str, Any]:
    table = office_table(configuration)
    return {
        "offices": [
            {"key": o.key, "name_en": o.name_en, "name_ne": o.name_ne}
            for o in table.offices.values()
        ],
        "categories": {c.value: key for c, key in table.categories.items()},
        "road_classes": dict(table.road_classes),
        "overrides": (configuration or {}).get("responsible_offices") or {},
    }


@router.get("/municipalities")
async def list_municipalities(
    db: AsyncSession = Depends(get_db), _: Principal = Depends(_admin)
) -> list[dict[str, Any]]:
    counts: dict[Any, int] = dict(
        (
            await db.execute(
                select(Ward.municipality_id, func.count()).group_by(Ward.municipality_id)
            )
        )
        .tuples()
        .all()
    )
    rows = (await db.scalars(select(Municipality).order_by(Municipality.name))).all()
    return [
        {
            "id": str(m.id),
            "code": m.code,
            "name": m.name,
            "name_ne": m.name_ne,
            "boundary_loaded": m.boundary is not None,
            "wards": int(counts.get(m.id, 0)),
        }
        for m in rows
    ]


@router.get("/municipalities/{code}/offices")
async def get_offices(
    code: str, db: AsyncSession = Depends(get_db), _: Principal = Depends(_admin)
) -> dict[str, Any]:
    return _offices_view((await _municipality(db, code)).configuration)


@router.put("/municipalities/{code}/offices")
async def put_offices(
    code: str,
    payload: OfficesBody,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(_admin),
) -> dict[str, Any]:
    municipality = await _municipality(db, code)
    known = {o["key"] for o in _offices_view(None)["offices"]}
    problems = [f"unknown office {k}" for k in payload.offices if k not in known]
    problems += [
        f"unknown category {c}" for c in payload.categories if c not in IncidentCategory.values()
    ]
    problems += [
        f"unknown office {k}"
        for k in (*payload.categories.values(), *payload.road_classes.values())
        if k not in known
    ]
    if problems:
        raise HTTPException(status_code=422, detail="; ".join(sorted(set(problems))))
    before = (municipality.configuration or {}).get("responsible_offices")
    overrides = {
        "offices": {k: v.model_dump() for k, v in payload.offices.items()},
        "categories": payload.categories,
        "road_classes": payload.road_classes,
    }
    municipality.configuration = {
        **(municipality.configuration or {}),
        "responsible_offices": overrides,
    }
    _audit(
        db,
        principal,
        "admin.municipality.offices",
        "municipality",
        code,
        previous=before,
        new=overrides,
        reason=payload.reason,
        municipality_id=municipality.id,
    )
    await db.commit()
    return _offices_view(municipality.configuration)


@router.get("/municipalities/{code}/sla")
async def get_sla(
    code: str, db: AsyncSession = Depends(get_db), _: Principal = Depends(_admin)
) -> dict[str, Any]:
    municipality = await _municipality(db, code)
    return {
        "hours": sla.targets(municipality.configuration),
        "overrides": (municipality.configuration or {}).get("sla_hours") or {},
        "defaults": sla.DEFAULT_HOURS,
    }


@router.put("/municipalities/{code}/sla")
async def put_sla(
    code: str,
    payload: SlaBody,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(_admin),
) -> dict[str, Any]:
    municipality = await _municipality(db, code)
    problems = []
    for kind, bands in payload.hours.items():
        if kind not in sla.DEFAULT_HOURS:
            problems.append(f"unknown category {kind}")
            continue
        for band, value in bands.items():
            if band not in sla.BANDS:
                problems.append(f"unknown band {band}")
            elif not 1 <= value <= 24 * 90:
                problems.append(f"{kind}.{band} must be 1 to 2160 hours")
    if problems:
        raise HTTPException(status_code=422, detail="; ".join(problems))
    before = (municipality.configuration or {}).get("sla_hours")
    municipality.configuration = {**(municipality.configuration or {}), "sla_hours": payload.hours}
    _audit(
        db,
        principal,
        "admin.municipality.sla",
        "municipality",
        code,
        previous=before,
        new=payload.hours,
        reason=payload.reason,
        municipality_id=municipality.id,
    )
    await db.commit()
    return await get_sla(code, db, principal)


@router.get("/municipalities/{code}/wards")
async def list_wards(
    code: str, db: AsyncSession = Depends(get_db), _: Principal = Depends(_admin)
) -> list[dict[str, Any]]:
    municipality = await _municipality(db, code)
    rows = await db.execute(
        select(Ward, func.ST_Area(func.Geography(Ward.geometry)) / 1e6)
        .where(Ward.municipality_id == municipality.id)
        .order_by(Ward.code)
    )
    return [
        {
            "id": str(w.id),
            "code": w.code,
            "name": w.name,
            "name_ne": w.name_ne,
            "area_km2": round(float(km2), 3) if km2 is not None else None,
            "source_version": w.source_version,
        }
        for w, km2 in rows.all()
    ]


class BoundaryImport(BaseModel):
    geojson: dict[str, Any]
    source_version: str = Field(min_length=1, max_length=128)
    dry_run: bool = False


@router.post("/boundaries/import")
async def import_boundaries(
    payload: BoundaryImport,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(_admin),
) -> dict[str, Any]:
    try:
        areas = geojson_areas(payload.geojson, f"admin:{payload.source_version}")
    except BoundaryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    counts = {
        "municipalities": sum(1 for a in areas if a.kind == "municipality"),
        "wards": sum(1 for a in areas if a.kind == "ward"),
    }
    if payload.dry_run:
        return {"dry_run": True, "read": counts}
    result = await load(db, areas, source_version=payload.source_version)
    summary = {
        "municipalities_added": result.municipalities_added,
        "municipalities_updated": result.municipalities_updated,
        "wards_added": result.wards_added,
        "wards_updated": result.wards_updated,
        "wards_unplaced": result.wards_unplaced,
    }
    _audit(
        db,
        principal,
        "admin.boundaries.import",
        "boundaries",
        payload.source_version,
        new={"read": counts, **summary},
    )
    await db.commit()
    return {"dry_run": False, "read": counts, **summary}


# ------------------------------------------------------------------ rules


class RulesBody(BaseModel):
    values: dict[str, float]
    reason: str = Field(min_length=5, max_length=500)


@router.get("/rules")
async def get_rules(
    db: AsyncSession = Depends(get_db), _: Principal = Depends(_admin)
) -> dict[str, Any]:
    row = await rule_store.latest(db)
    return {
        "version": row.version if row else 0,
        **rule_store.describe(row.values if row else None),
    }


@router.put("/rules")
async def put_rules(
    payload: RulesBody,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(_admin),
) -> dict[str, Any]:
    row = await rule_store.latest(db)
    current = dict(row.values) if row else {}
    try:
        changed = rule_store.check({**current, **payload.values})
    except rule_store.RuleError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    version = (row.version if row else 0) + 1
    db.add(
        rule_store.RuleSet(
            version=version,
            values=changed,
            reason=payload.reason.strip(),
            created_by=principal.user_id,
        )
    )
    _audit(
        db,
        principal,
        "admin.rules.change",
        "rule_set",
        str(version),
        previous=current,
        new=changed,
        reason=payload.reason.strip(),
    )
    await db.commit()
    board = get_routing_service().evidence_board
    board.params = rule_store.params(changed)
    cache = getattr(board.rules, "__self__", None)
    if isinstance(cache, rule_store.RuleCache):
        cache.forget()
    await board.changed()
    return {"version": version, **rule_store.describe(changed)}


@router.get("/rules/history")
async def rules_history(
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    _: Principal = Depends(_admin),
) -> list[dict[str, Any]]:
    rows = (
        await db.scalars(
            select(rule_store.RuleSet).order_by(rule_store.RuleSet.version.desc()).limit(limit)
        )
    ).all()
    return [
        {
            "version": r.version,
            "values": r.values,
            "reason": r.reason,
            "created_by": str(r.created_by),
            "created_at": r.created_at,
        }
        for r in rows
    ]


# ------------------------------------------------------------------ audit

AUDIT_COLUMNS = (
    "at",
    "source",
    "actor_user_id",
    "actor_username",
    "action",
    "resource_type",
    "resource_id",
    "reason",
)


@router.get("/audit", response_model=None)
async def audit_list(
    actor: uuid.UUID | None = None,
    action: str | None = Query(default=None, max_length=64, description="A prefix, e.g. incident."),
    resource_type: str | None = Query(default=None, max_length=64),
    resource_id: str | None = Query(default=None, max_length=128),
    start: datetime | None = Query(default=None, alias="from"),
    end: datetime | None = Query(default=None, alias="to"),
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    format: Literal["json", "csv"] = "json",
    db: AsyncSession = Depends(get_db),
    _: Principal = Depends(_admin),
) -> dict[str, Any] | Response:
    end = end or datetime.now(UTC)
    start = start or end - timedelta(days=30)
    query = select(AuditLog).where(AuditLog.created_at >= start, AuditLog.created_at < end)
    if actor is not None:
        query = query.where(AuditLog.actor_user_id == actor)
    if action:
        query = query.where(AuditLog.action.startswith(action))
    if resource_type:
        query = query.where(AuditLog.resource_type == resource_type)
    if resource_id:
        query = query.where(AuditLog.resource_id == resource_id)
    entries: list[dict[str, Any]] = [
        {
            "at": row.created_at,
            "source": "audit_log",
            "actor_user_id": str(row.actor_user_id) if row.actor_user_id else None,
            "action": row.action,
            "resource_type": row.resource_type,
            "resource_id": row.resource_id,
            "previous": row.previous_value,
            "new": row.new_value,
            "reason": row.reason,
        }
        for row in (
            await db.scalars(query.order_by(AuditLog.created_at.desc()).limit(offset + limit))
        ).all()
    ]
    wants_road = not action or "road_update.".startswith(action) or action.startswith("road_update")
    if resource_type in (None, "road_update") and wants_road:
        road = (
            select(RoadUpdateEvent, RoadUpdate.municipality_id)
            .join(RoadUpdate, RoadUpdate.id == RoadUpdateEvent.road_update_id)
            .where(RoadUpdateEvent.at >= start, RoadUpdateEvent.at < end)
        )
        if actor is not None:
            road = road.where(RoadUpdateEvent.actor_id == actor)
        if resource_id:
            road = road.where(RoadUpdateEvent.road_update_id == _uuid_or_none(resource_id))
        for event, _municipality_id in (
            await db.execute(road.order_by(RoadUpdateEvent.at.desc()).limit(offset + limit))
        ).all():
            entries.append(
                {
                    "at": event.at,
                    "source": "road_update_events",
                    "actor_user_id": str(event.actor_id),
                    "action": f"road_update.{event.action.lower()}",
                    "resource_type": "road_update",
                    "resource_id": str(event.road_update_id),
                    "previous": event.before,
                    "new": event.after,
                    "reason": None,
                }
            )
    entries.sort(key=lambda e: e["at"], reverse=True)
    page = entries[offset : offset + limit]
    ids = {uuid.UUID(e["actor_user_id"]) for e in page if e["actor_user_id"]}
    names: dict[Any, str] = (
        dict(
            (
                await db.execute(
                    select(OfficialCredential.user_id, OfficialCredential.username).where(
                        OfficialCredential.user_id.in_(ids)
                    )
                )
            )
            .tuples()
            .all()
        )
        if ids
        else {}
    )
    for entry in page:
        entry["actor_username"] = (
            names.get(uuid.UUID(entry["actor_user_id"])) if entry["actor_user_id"] else None
        )
    if format == "csv":
        out = io.StringIO()
        writer = csv.DictWriter(
            out, fieldnames=list(AUDIT_COLUMNS), extrasaction="ignore", lineterminator="\n"
        )
        writer.writeheader()
        for entry in page:
            writer.writerow({k: cell(entry.get(k)) for k in AUDIT_COLUMNS})
        return Response(
            out.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="civix-audit.csv"'},
        )
    return {"from": start, "to": end, "count": len(page), "entries": page}


def _uuid_or_none(value: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


__all__ = ["router"]
