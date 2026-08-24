"""Validated observation ingestion that emits a durable workflow event."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from geoalchemy2.shape import from_shape
from shapely.geometry import Point
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.core_schemas import ObservationCreate
from app.domain.core_models import MediaAsset, ObservationMedia
from app.domain.enums import ObservationDataType, ObservationSourceType
from app.domain.models import Observation
from app.infrastructure.database import get_db
from app.security.auth import get_principal
from app.security.rbac import Principal
from app.services.workflows import enqueue_domain_event

router = APIRouter(tags=["observations"])


@router.post("/observations", status_code=202)
async def create_observation(
    payload: ObservationCreate,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(get_principal),
) -> dict[str, str | bool]:
    if principal.municipality_id is None:
        raise HTTPException(status_code=422, detail="A municipality context is required")

    if payload.source_id:
        existing = await session.execute(
            select(Observation).where(
                Observation.municipality_id == principal.municipality_id,
                Observation.source_type == ObservationSourceType.CITIZEN,
                Observation.source_provider_id == payload.source_id,
            )
        )
        duplicate = existing.scalars().first()
        if duplicate is not None:
            return {"observation_id": str(duplicate.id), "duplicate": True}

    if payload.media_asset_ids:
        assets = await session.execute(
            select(MediaAsset).where(MediaAsset.id.in_(payload.media_asset_ids))
        )
        if len(list(assets.scalars().all())) != len(set(payload.media_asset_ids)):
            raise HTTPException(status_code=422, detail="Unknown media asset")

    observation = Observation(
        municipality_id=principal.municipality_id,
        submitting_user_id=principal.user_id,
        source_type=ObservationSourceType.CITIZEN,
        source_provider_id=payload.source_id,
        data_type=(
            ObservationDataType.IMAGE if payload.media_asset_ids else ObservationDataType.TEXT
        ),
        event_category=payload.category_suggested,
        submitter_category=payload.category_suggested,
        location=from_shape(Point(payload.longitude, payload.latitude), srid=4326),
        observed_at=payload.observed_at,
        received_at=datetime.now(UTC),
        description=payload.description,
        raw_payload=payload.raw_metadata,
        provenance={"kind": "CITIZEN_SUBMISSION"},
    )
    session.add(observation)
    await session.flush()
    for position, media_id in enumerate(payload.media_asset_ids):
        session.add(
            ObservationMedia(
                observation_id=observation.id,
                media_asset_id=media_id,
                position=position,
            )
        )
    await enqueue_domain_event(
        session,
        aggregate_type="observation",
        aggregate_id=observation.id,
        event_type="observation.received",
        payload={"observation_id": str(observation.id)},
    )
    await session.commit()
    return {"observation_id": str(observation.id), "duplicate": False}
