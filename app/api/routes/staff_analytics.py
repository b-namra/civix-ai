"""``GET /staff/analytics``: counts, times, service targets and worst roads, with CSV.

Staff (viewer and up) see their own municipality; an administrator with none sees
all. ``format=csv`` with ``section`` gives one table as a CSV file.
"""

from __future__ import annotations

import csv
import io
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.csv_safe import cell
from app.domain.core_models import Ward
from app.domain.report_categories import incident_category, report_category
from app.infrastructure.database import get_db
from app.security.auth import require_permission
from app.security.rbac import Permission, Principal
from app.security.ward_scope import require_ward
from app.staff import analytics

router = APIRouter(tags=["staff-analytics"])

MAX_DAYS = 366


@router.get("/staff/analytics", response_model=None)
async def staff_analytics(
    start: datetime | None = Query(default=None, alias="from"),
    end: datetime | None = Query(default=None, alias="to"),
    bucket: Literal["day", "week"] = "day",
    category: list[str] | None = Query(default=None),
    ward: str | None = Query(default=None, max_length=64),
    top_roads: int = Query(default=10, ge=1, le=50),
    format: Literal["json", "csv"] = "json",
    section: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_permission(Permission.VIEW_INTERNAL_OBSERVATIONS)),
) -> dict[str, Any] | Response:
    now = datetime.now(UTC)
    end = end or now
    start = start or end - timedelta(days=30)
    if start.tzinfo is None or end.tzinfo is None:
        raise HTTPException(status_code=422, detail="Give times with a time zone")
    if not start < end or end - start > timedelta(days=MAX_DAYS):
        raise HTTPException(
            status_code=422, detail=f"from must be before to, at most {MAX_DAYS} days"
        )
    kinds = None
    if category:
        kinds = set()
        for value in category:
            kind = report_category(incident_category(value))
            if kind is None:
                raise HTTPException(status_code=422, detail=f"Unknown category: {value}")
            kinds.add(str(kind))
    ward_id = None
    if ward:
        query = select(Ward).where(Ward.code == ward)
        if principal.municipality_id is not None:
            query = query.where(Ward.municipality_id == principal.municipality_id)
        place = (await db.scalars(query)).first()
        if place is None:
            raise HTTPException(status_code=404, detail="Unknown ward")
        require_ward(principal, place)
        ward_id = place.id
    if format == "csv" and section not in analytics.CSV_SECTIONS:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "Choose a section for CSV",
                "sections": sorted(analytics.CSV_SECTIONS),
            },
        )
    result = await analytics.build(
        db,
        municipality_id=principal.municipality_id,
        window=analytics.Window(start, end, bucket),
        now=now,
        kinds=kinds,
        ward_ids=frozenset({ward_id}) if ward_id else principal.ward_ids or None,
        top_roads=top_roads,
    )
    if format == "json":
        return result
    assert section is not None
    path, columns = analytics.CSV_SECTIONS[section]
    rows: Any = result
    for key in path:
        rows = rows[key]
    out = io.StringIO()
    writer = csv.DictWriter(
        out, fieldnames=list(columns), extrasaction="ignore", lineterminator="\n"
    )
    writer.writeheader()
    for row in rows:
        writer.writerow({k: cell(row.get(k)) for k in columns})
    name = f"civix-{section}-{start.date().isoformat()}-{end.date().isoformat()}.csv"
    return Response(
        out.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


__all__ = ["router"]
