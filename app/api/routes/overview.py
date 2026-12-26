"""GET /overview: the public city overview. Aggregates only; cacheable for 60 s."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import IncidentCategory
from app.infrastructure.config import settings
from app.infrastructure.database import get_db
from app.overview.build import build, overview_cache

router = APIRouter(tags=["overview"])


@router.get("/overview")
async def city_overview(
    response: Response,
    category: IncidentCategory | None = Query(
        default=None, description="Only this incident category (heatmap and area counts)."
    ),
    window: Literal["24h", "7d", "30d"] = Query(
        default="7d", description="Heatmap: incidents last seen within this time."
    ),
    include_layer: bool = Query(
        default=True, description="Include the GeoJSON layer of roads that are not OK."
    ),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """The whole city at a glance, with no personal data.

    - **heatmap**: open public incidents counted on a fixed grid of about 350 m;
      cells with fewer than 3 are hidden. No individual locations, ids or reporters.
    - **roads**: count and km of roads closed, restricted, likely blocked, in caution,
      and flood-prone (relative; scaled by live rain), with a light GeoJSON layer.
    - **warnings**: official closures starting in the next 72 h, active official
      alerts, and forecast rain above the reporting threshold in the next 24 h.
    - **areas**: the same per municipality, and per ward where wards are loaded.
    - **sources**: when each input last changed or was fetched.
    """
    key = (category, window, include_layer)
    body = await overview_cache.get(
        key, lambda: build(db, category=category, window=window, include_layer=include_layer)
    )
    if body.get("roads", {}).get("loading"):
        # Not final: a browser or proxy must ask again, or the page would keep showing it.
        response.headers["Cache-Control"] = "no-store"
    else:
        response.headers["Cache-Control"] = (
            f"public, max-age={round(settings.overview_cache_seconds)}"
        )
    return body
