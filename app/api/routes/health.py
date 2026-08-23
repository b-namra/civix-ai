"""Health-check route."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.schemas import HealthSchema
from app.infrastructure.database import get_db

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthSchema)
async def health(session: AsyncSession = Depends(get_db)) -> HealthSchema:
    """Return service health, including a database connectivity probe."""
    database_status = "unavailable"
    try:
        await session.execute(text("SELECT 1"))
        database_status = "connected"
    except Exception:  # pragma: no cover - depends on live DB
        database_status = "unavailable"

    status = "ok" if database_status == "connected" else "degraded"
    return HealthSchema(
        status=status,
        version="0.1.0",
        database=database_status,
    )


__all__ = ["router"]
