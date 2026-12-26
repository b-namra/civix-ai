"""Private direct uploads: a signed PUT bound to the declared size and type, then a check.

1. ``POST /media/uploads`` with ``mime_type``, ``size_bytes`` and ``integrity_sha256``:
   refuses a declared size over ``MAX_UPLOAD_BYTES`` (413) or a type not allowed
   (415), and returns a PUT link that only accepts exactly that many bytes of that
   type (``required_content_type`` and ``required_content_length``).
2. ``POST /media/uploads/{id}/complete`` after the PUT: checks what was stored and
   deletes it if it is too large, a different size, or not of the declared type.
   A report can't use a rejected upload.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.core_schemas import MediaUploadCreate
from app.domain.core_models import MediaAsset, ObservationMedia
from app.infrastructure.config import settings
from app.infrastructure.database import get_db
from app.photoai.trigger import request_photo_check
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
            key=key, mime_type=payload.mime_type, size_bytes=payload.size_bytes
        ),
        "required_content_type": payload.mime_type,
        "required_content_length": str(payload.size_bytes),
    }


#: processing_state values after the check. A rejected asset keeps the reason.
UPLOADED = "UPLOADED"
REJECTED_PREFIX = "REJECTED:"


@router.post("/media/uploads/{asset_id}/complete")
async def complete_media_upload(
    asset_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    """Check the uploaded file; delete and reject it if it is not what was declared."""
    asset = await session.get(MediaAsset, asset_id)
    if asset is None or not asset.storage_key.startswith(f"original/{principal.municipality_id}/"):
        raise HTTPException(status_code=404, detail="Upload not found")
    if asset.processing_state == UPLOADED or asset.processing_state.startswith(REJECTED_PREFIX):
        return _check_view(asset)
    check = await asyncio.to_thread(
        ObjectStorageService().verify_upload,
        key=asset.storage_key,
        mime_type=asset.mime_type,
        size_bytes=asset.size_bytes,
    )
    if check.state == "NOT_UPLOADED":
        raise HTTPException(
            status_code=409, detail={"code": "NOT_UPLOADED", "message": "Upload the file first."}
        )
    asset.processing_state = UPLOADED if check.ok else f"{REJECTED_PREFIX}{check.reason}"
    await session.commit()
    if check.ok and await session.scalar(
        select(ObservationMedia.observation_id)
        .where(ObservationMedia.media_asset_id == asset.id)
        .limit(1)
    ):
        request_photo_check()  # its report is already in: look at the photo now
    if not check.ok:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "UPLOAD_REJECTED",
                "reason": check.reason,
                "message": "The file did not match what was declared and was deleted.",
            },
        )
    return _check_view(asset)


def _check_view(asset: MediaAsset) -> dict[str, Any]:
    rejected = asset.processing_state.startswith(REJECTED_PREFIX)
    return {
        "media_asset_id": str(asset.id),
        "state": "REJECTED" if rejected else asset.processing_state,
        "reason": asset.processing_state.removeprefix(REJECTED_PREFIX) if rejected else None,
    }
