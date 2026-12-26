"""A short-lived link to an incident's after-photo, so the app can show the fix.

Who may see it: staff of the incident's municipality (and system admins), and the
citizens whose reports are part of the incident, who are asked to confirm the fix.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.core_models import IncidentObservation, MediaAsset
from app.domain.enums import UserRole
from app.domain.models import Incident, IncidentEvent, Observation
from app.infrastructure.config import settings
from app.infrastructure.database import get_db
from app.infrastructure.media_links import signed_download
from app.security.auth import get_principal
from app.security.rbac import Principal
from app.security.sessions import OFFICIAL_ROLES

router = APIRouter(tags=["incidents"])

NOT_FOUND = HTTPException(status_code=404, detail="No after-photo for this incident")


async def _may_see(session: AsyncSession, principal: Principal, incident: Incident) -> bool:
    if principal.role is UserRole.SYSTEM_ADMIN:
        return True
    if principal.role in OFFICIAL_ROLES:
        return principal.municipality_id == incident.municipality_id
    reported = await session.scalar(
        select(Observation.id)
        .join(IncidentObservation, IncidentObservation.observation_id == Observation.id)
        .where(
            IncidentObservation.incident_id == incident.id,
            Observation.submitting_user_id == principal.user_id,
        )
        .limit(1)
    )
    return reported is not None


@router.get("/incidents/{incident_id}/after-photo")
async def after_photo(
    incident_id: str,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    """``{"url", "expires_at", "media_asset_id", "resolved_at"}``. The link works for
    ``AFTER_PHOTO_URL_SECONDS`` (default 300); ask again for a fresh one."""
    try:
        key = uuid.UUID(incident_id)
    except ValueError:
        raise NOT_FOUND from None
    incident = await session.get(Incident, key)
    if incident is None or not await _may_see(session, principal, incident):
        raise NOT_FOUND  # same answer whether it exists or not
    event = await session.scalar(
        select(IncidentEvent)
        .where(
            IncidentEvent.incident_id == incident.id,
            IncidentEvent.event_type == "incident_resolved",
        )
        .order_by(IncidentEvent.timestamp.desc())
        .limit(1)
    )
    asset_id = (event.event_metadata or {}).get("after_photo_media_asset_id") if event else None
    if not asset_id:
        raise NOT_FOUND
    asset = await session.get(MediaAsset, uuid.UUID(asset_id))
    if asset is None:
        raise NOT_FOUND
    storage_key = asset.public_storage_key or asset.storage_key
    url, expires_at = signed_download(storage_key, settings.after_photo_url_seconds)
    resolved_at: datetime | None = incident.resolved_at
    return {
        "media_asset_id": str(asset.id),
        "url": url,
        "expires_at": expires_at,
        "mime_type": asset.mime_type,
        "resolved_at": resolved_at,
    }
