"""GET /municipalities: the list a sign-up form chooses from. Public."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.core_models import Municipality, Ward
from app.infrastructure.database import get_db

router = APIRouter(tags=["municipalities"])


@router.get("/municipalities")
async def list_municipalities(
    response: Response, db: AsyncSession = Depends(get_db)
) -> list[dict[str, Any]]:
    """The municipalities served, by name: code (what sign-up takes), Nepali name,
    whether the boundary is loaded, and how many wards are loaded. Once boundaries are
    loaded, only municipalities with one are listed: the service area."""
    wards = (
        select(Ward.municipality_id, func.count().label("n"))
        .group_by(Ward.municipality_id)
        .subquery()
    )
    rows = (
        await db.execute(
            select(
                Municipality.code,
                Municipality.name,
                Municipality.name_ne,
                Municipality.boundary.is_not(None),
                wards.c.n,
            )
            .outerjoin(wards, wards.c.municipality_id == Municipality.id)
            .where(~Municipality.code.like("test-%"))
            .order_by(Municipality.name)
        )
    ).all()
    if any(loaded for _, _, _, loaded, _ in rows):
        rows = [row for row in rows if row[3]]
    response.headers["Cache-Control"] = "public, max-age=300"
    return [
        {
            "code": code,
            "name": name,
            "name_ne": name_ne,
            "boundary_loaded": bool(loaded),
            "wards": int(n or 0),
        }
        for code, name, name_ne, loaded, n in rows
    ]
