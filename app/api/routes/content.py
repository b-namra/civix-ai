"""Help and about content for the apps, so it can change without an app release.

* ``GET /content``: the pages there are.
* ``GET /content/{key}``: one page (``help``, ``about``) in English and Nepali, or
  one language with ``lang``. Public and cacheable; ``version`` 0 is the default text.
* ``PUT /admin/content/{key}``, ``POST /admin/content/{key}/reset``,
  ``GET /admin/content/{key}/history``: administrators only, audit-logged.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.content.defaults import DEFAULTS
from app.content.models import ContentPageVersion
from app.domain.core_models import AuditLog
from app.domain.enums import UserRole
from app.infrastructure.database import get_db
from app.security.auth import get_principal
from app.security.rbac import Principal, staff_only

router = APIRouter(tags=["content"])


class Section(BaseModel):
    id: str = Field(min_length=1, max_length=40, pattern=r"^[a-z0-9_]+$")
    heading: str = Field(min_length=1, max_length=120)
    body: str = Field(min_length=1, max_length=4000)


class Language(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    sections: list[Section] = Field(min_length=1, max_length=30)


class PageBody(BaseModel):
    en: Language
    ne: Language
    reason: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _same_sections(self) -> PageBody:
        ids_en = [s.id for s in self.en.sections]
        if len(set(ids_en)) != len(ids_en):
            raise ValueError("Section ids must be unique")
        if ids_en != [s.id for s in self.ne.sections]:
            raise ValueError("English and Nepali need the same sections in the same order")
        return self


async def _latest(db: AsyncSession, key: str) -> ContentPageVersion | None:
    query = (
        select(ContentPageVersion)
        .where(ContentPageVersion.key == key)
        .order_by(ContentPageVersion.version.desc())
        .limit(1)
    )
    row: ContentPageVersion | None = (await db.scalars(query)).first()
    return row


def _known(key: str) -> None:
    if key not in DEFAULTS:
        raise HTTPException(status_code=404, detail="No such page")


async def _page(db: AsyncSession, key: str) -> tuple[int, dict[str, Any], Any]:
    row = await _latest(db, key)
    if row is None:
        return 0, DEFAULTS[key], None
    return row.version, row.body, row.created_at


@router.get("/content")
async def list_content(
    response: Response, db: AsyncSession = Depends(get_db)
) -> list[dict[str, Any]]:
    response.headers["Cache-Control"] = "public, max-age=300"
    pages = []
    for key in DEFAULTS:
        version, body, updated = await _page(db, key)
        pages.append(
            {
                "key": key,
                "version": version,
                "title": {"en": body["en"]["title"], "ne": body["ne"]["title"]},
                "updated_at": updated,
            }
        )
    return pages


@router.get("/content/{key}")
async def get_content(
    key: str,
    response: Response,
    lang: Literal["en", "ne"] | None = None,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    _known(key)
    version, body, updated = await _page(db, key)
    response.headers["Cache-Control"] = "public, max-age=300"
    response.headers["ETag"] = f'"{key}-v{version}"'
    content: dict[str, Any] = {lang: body[lang]} if lang else {"en": body["en"], "ne": body["ne"]}
    return {"key": key, "version": version, "updated_at": updated, **content}


@staff_only
def _admin(principal: Principal = Depends(get_principal)) -> Principal:
    if principal.role is not UserRole.SYSTEM_ADMIN:
        raise HTTPException(status_code=403, detail="Administrators only")
    return principal


async def _save(
    db: AsyncSession,
    principal: Principal,
    key: str,
    body: dict[str, Any],
    reason: str | None,
    action: str,
) -> dict[str, Any]:
    row = await _latest(db, key)
    version = (row.version if row else 0) + 1
    db.add(
        ContentPageVersion(
            key=key, version=version, body=body, reason=reason, created_by=principal.user_id
        )
    )
    db.add(
        AuditLog(
            actor_user_id=principal.user_id,
            municipality_id=None,
            action=f"admin.content.{action}",
            resource_type="content_page",
            resource_id=key,
            previous_value={"version": row.version if row else 0},
            new_value={"version": version},
            reason=reason,
        )
    )
    await db.commit()
    return {"key": key, "version": version, **body}


@router.put("/admin/content/{key}")
async def put_content(
    key: str,
    payload: PageBody,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(_admin),
) -> dict[str, Any]:
    _known(key)
    body = payload.model_dump(exclude={"reason"})
    return await _save(db, principal, key, body, payload.reason, "edit")


@router.post("/admin/content/{key}/reset")
async def reset_content(
    key: str,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(_admin),
) -> dict[str, Any]:
    _known(key)
    return await _save(db, principal, key, DEFAULTS[key], "Back to the default text", "reset")


@router.get("/admin/content/{key}/history")
async def content_history(
    key: str,
    db: AsyncSession = Depends(get_db),
    _: Principal = Depends(_admin),
) -> list[dict[str, Any]]:
    _known(key)
    rows = (
        await db.scalars(
            select(ContentPageVersion)
            .where(ContentPageVersion.key == key)
            .order_by(ContentPageVersion.version.desc())
            .limit(50)
        )
    ).all()
    return [
        {
            "version": r.version,
            "reason": r.reason,
            "created_by": str(r.created_by),
            "created_at": r.created_at,
            "title": {"en": r.body["en"]["title"], "ne": r.body["ne"]["title"]},
        }
        for r in rows
    ]


__all__ = ["router"]
