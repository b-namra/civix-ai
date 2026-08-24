"""Private direct-upload initialization with MIME and size enforcement."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.core_schemas import MediaUploadCreate
from app.domain.core_models import MediaAsset
from app.infrastructure.config import settings
from app.infrastructure.database import get_db
from app.security.auth import get_principal
from app.security.rbac import Principal
from app.services.object_storage import ObjectStorageService

router = APIRouter(tags=["media"])


@router.post("/media/uploads", status_code=201)
async def initialize_media_upload(
    payload: MediaUploadCreate,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(get_principal),
) -> dict[str, str]:
    if payload.size_bytes > settings.max_upload_bytes:
        raise HTTPException(status_code=413, detail="Upload exceeds configured size limit")
    if payload.mime_type not in settings.allowed_upload_mime_types:
        raise HTTPException(status_code=415, detail="Unsupported media type")
    asset_id = uuid.uuid4()
    extension = {"image/jpeg": "jpg", "image/png": "png", "video/mp4": "mp4"}[payload.mime_type]
    key = f"original/{principal.municipality_id}/{asset_id}.{extension}"
    asset = MediaAsset(
        id=asset_id,
        storage_key=key,
        original_storage_key=key,
        mime_type=payload.mime_type,
        size_bytes=payload.size_bytes,
        integrity_sha256=payload.integrity_sha256.lower(),
        processing_state="AWAITING_UPLOAD",
        privacy_processing_state="PENDING",
    )
    session.add(asset)
    await session.commit()
    return {
        "media_asset_id": str(asset.id),
        "upload_url": ObjectStorageService().sign_private_upload(
            key=key, mime_type=payload.mime_type
        ),
        "required_content_type": payload.mime_type,
    }
