"""Validated observation ingestion that emits a durable workflow event.

A citizen's observation carries GPS. It is linked to the nearest road stretch
within ``Params.report_snap_max_m`` (or kept unlinked, and the answer says so),
and, when its category or ``road_condition`` says something about the road, it
also goes to the road evidence service as that citizen's report.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from geoalchemy2.shape import from_shape
from shapely.geometry import Point
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.core_schemas import ObservationCreate
from app.boundaries.placement import (
    NEAREST_WARD,
    OUTSIDE_SERVICE_AREA,
    WARD_UNKNOWN,
    place,
)
from app.domain.core_models import MediaAsset, ObservationMedia
from app.domain.enums import ObservationDataType, ObservationSourceType
from app.domain.models import Observation
from app.infrastructure.database import get_db
from app.photoai.detector import load_detector
from app.photoai.jobs import photo_ai_view
from app.photoai.trigger import request_photo_check
from app.photocapture.capture import checks, place_names
from app.roadevidence.linking import (
    RoadLink,
    condition_for,
    current_status,
    link_point,
)
from app.roadevidence.reporting import (
    RateLimited,
    RateLimiter,
    RateLimiterUnavailable,
    check_report_limits,
    client_address,
    get_report_limiter,
    keyed_hash,
)
from app.routing.service import get_routing_service
from app.security.auth import get_principal
from app.security.rbac import Principal
from app.services.workflows import enqueue_domain_event

logger = logging.getLogger(__name__)

router = APIRouter(tags=["observations"])


def _link_body(link: RoadLink) -> dict[str, Any]:
    return {
        "reason": link.reason.value,
        "distance_m": None if link.distance_m is None else round(link.distance_m, 1),
        "max_m": link.max_m,
        "message": link.message(),
    }


@router.post("/observations", status_code=202)
async def create_observation(
    payload: ObservationCreate,
    request: Request,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(get_principal),
    limiter: RateLimiter = Depends(get_report_limiter),
    x_device_id: str | None = Header(default=None, max_length=128),
) -> dict[str, Any]:
    # With boundaries loaded, the report belongs to the municipality it is in, not the
    # reporter's home municipality; outside the service area it isn't taken at all.
    placement = await place(session, payload.longitude, payload.latitude)
    if placement.status == OUTSIDE_SERVICE_AREA:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "OUTSIDE_SERVICE_AREA",
                "message": "This place is outside the area Civix covers (the Kathmandu Valley).",
                "message_ne": "यो ठाउँ सिभिक्सले समेट्ने क्षेत्र (काठमाडौं उपत्यका) बाहिर छ।",
            },
        )
    municipality_id = placement.municipality_id or principal.municipality_id
    if municipality_id is None:
        raise HTTPException(status_code=422, detail="A municipality context is required")
    service = get_routing_service()

    if payload.source_id:
        # Two identical sends at the same moment (a double tap, a retry) must make one
        # report: hold a lock on this source id for the rest of the transaction, so the
        # second request waits and then finds the first one.
        await session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
            {"key": f"observation:{municipality_id}:{payload.source_id}"},
        )
        existing = await session.execute(
            select(Observation).where(
                Observation.municipality_id == municipality_id,
                Observation.source_type == ObservationSourceType.CITIZEN,
                Observation.source_provider_id == payload.source_id,
            )
        )
        duplicate = existing.scalars().first()
        if duplicate is not None:
            return {
                "observation_id": str(duplicate.id),
                "duplicate": True,
                "road_stretch_id": duplicate.road_stretch_id,
                "road_status": await current_status(service, duplicate.road_stretch_id),
            }

    if payload.media_asset_ids:
        assets = await session.execute(
            select(MediaAsset).where(MediaAsset.id.in_(payload.media_asset_ids))
        )
        found = list(assets.scalars().all())
        if len(found) != len(set(payload.media_asset_ids)):
            raise HTTPException(status_code=422, detail="Unknown media asset")
        if any(a.processing_state.startswith("REJECTED:") for a in found):
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "UPLOAD_REJECTED",
                    "message": "A photo was rejected; take it again.",
                },
            )

    board = service.evidence_board
    link = await link_point(service, payload.latitude, payload.longitude, board.params)

    provenance: dict[str, Any] = {"kind": "CITIZEN_SUBMISSION", "placement": placement.status}
    if placement.status == WARD_UNKNOWN:
        provenance["ward"] = "unknown"
    elif placement.status == NEAREST_WARD:
        provenance["ward"] = "nearest"  # in a gap between ward outlines
    observation = Observation(
        municipality_id=municipality_id,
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
        provenance=provenance,
        road_stretch_id=link.road_stretch_id,
        road_snap_m=link.distance_m,
    )
    session.add(observation)
    await session.flush()
    await _link_photos(session, payload, observation)
    await enqueue_domain_event(
        session,
        aggregate_type="observation",
        aggregate_id=observation.id,
        event_type="observation.received",
        payload={"observation_id": str(observation.id)},
    )
    await session.commit()
    if payload.media_asset_ids and any(a.processing_state == "UPLOADED" for a in found):
        request_photo_check()  # don't wait for the timer; it stays as the backup

    # The civic report is stored whatever happens next; the road report is extra.
    condition = condition_for(payload.category_suggested, payload.road_condition)
    road_report: dict[str, Any] = {"submitted": False, "condition": None, "reason": None}
    if link.road_stretch_id is None:
        road_report["reason"] = link.reason.value
    elif condition is None:
        road_report["reason"] = "SAYS_NOTHING_ABOUT_THE_ROAD"
    else:
        source_key = keyed_hash(client_address(request), "address")
        try:
            await check_report_limits(
                limiter, account=str(principal.user_id), source_key=source_key
            )
        except RateLimited:
            road_report["reason"] = "RATE_LIMITED"
        except RateLimiterUnavailable:
            road_report["reason"] = "REPORTS_UNAVAILABLE"
        else:
            await board.submit_citizen(
                link.road_stretch_id,
                condition,
                reporter=str(principal.user_id),
                source_key=source_key,
                device_key=keyed_hash(x_device_id, "device"),
                reporter_since=principal.account_created_at,
                observation_id=str(observation.id),
            )
            road_report.update(submitted=True, condition=condition.value)
    return {
        "observation_id": str(observation.id),
        "placement": {
            "status": placement.status,
            "municipality_code": placement.municipality_code,
            "ward": placement.ward_code,
        },
        "duplicate": False,
        "road_stretch_id": link.road_stretch_id,
        "road_status": await current_status(service, link.road_stretch_id),
        "road_link": _link_body(link),
        "road_report": road_report,
        "photo_ai": photo_ai_view(len(payload.media_asset_ids), [], load_detector().reason),
    }


async def _link_photos(
    session: AsyncSession, payload: ObservationCreate, observation: Observation
) -> None:
    """Link the report's photos, with what the app recorded about each and the checks.

    A photo the app said nothing about counts as an ``upload`` with nothing recorded.
    The checks only flag photos for staff; they never refuse the report."""
    captures = {c.media_asset_id: c for c in payload.media_capture}
    received = observation.received_at or datetime.now(UTC)
    positioned = [
        c for c in captures.values() if c.latitude is not None and c.longitude is not None
    ]
    names: dict[str, tuple[str | None, Any]] = {}
    if positioned:
        try:  # a lookup problem leaves the names empty; it never refuses the report
            async with session.begin_nested():
                found_names = await place_names(
                    session,
                    [(float(c.latitude), float(c.longitude)) for c in positioned],  # type: ignore[arg-type]
                )
            names = dict(zip([c.media_asset_id for c in positioned], found_names, strict=True))
        except Exception:
            logger.warning("Road and ward of report photos not found", exc_info=True)
    for position, media_id in enumerate(payload.media_asset_ids):
        capture = captures.get(media_id)
        link = ObservationMedia(
            observation_id=observation.id,
            media_asset_id=media_id,
            position=position,
            received_at=received,
        )
        if capture is not None:
            found = checks(
                captured_at=capture.captured_at,
                latitude=capture.latitude,
                longitude=capture.longitude,
                accuracy_m=capture.accuracy_m,
                received_at=received,
                sent_later=payload.sent_later,
                pin_latitude=payload.latitude,
                pin_longitude=payload.longitude,
            )
            road_name, ward_id = names.get(media_id, (None, None))
            link.capture_source = capture.source
            link.captured_at = capture.captured_at
            link.capture_latitude = capture.latitude
            link.capture_longitude = capture.longitude
            link.capture_accuracy_m = capture.accuracy_m
            link.capture_heading = capture.heading
            link.capture_time_check = found.time_check
            link.capture_distance_m = found.distance_m
            link.capture_far_from_pin = found.far_from_pin
            link.capture_road_name = road_name
            link.capture_ward_id = ward_id
        session.add(link)


__all__ = ["router"]
