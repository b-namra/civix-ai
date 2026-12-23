"""FastAPI application entrypoint for the Civix AI platform (Phase 0A)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from typing import cast

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

from app.api.routes import (
    admin,
    after_photo,
    alerts,
    area_alerts,
    complaints,
    content,
    core_observations,
    duplicates,
    environment,
    gis,
    health,
    incidents,
    map_products,
    me,
    media,
    municipalities,
    my_reports,
    observations,
    official_auth,
    open311,
    operations,
    overview,
    places,
    public,
    public_incidents,
    replay,
    report_assist,
    reporter_response,
    responsible_office,
    road_clearance,
    road_updates,
    routing,
    routing_actions,
    staff_analytics,
    staff_events,
    staff_work,
    ward_scoreboard,
)
from app.infrastructure import production
from app.infrastructure.config import settings
from app.routing.engine import RoutingError
from app.routing.service import get_routing_service
from app.routing.trip_store import TripStoreError

logger = logging.getLogger(__name__)


async def _warm_road_network() -> None:
    """Load the road network in the background so the first route request is fast."""
    try:
        await get_routing_service().network()
    except RoutingError as exc:
        logger.warning("Road network not loaded at startup: %s", exc)
    _load_risk_table()


def _load_risk_table() -> None:
    """Read ROAD_RISK_TABLE_FILE once at startup, so a bad file shows in the log now."""
    risk = getattr(get_routing_service().evidence_board, "risk", None)
    load = getattr(risk, "load", None)
    if load is None:
        return
    try:
        status = load()
    except (OSError, ValueError) as exc:
        logger.warning("Risk table not loaded at startup: %s", exc)
        return
    logger.info(
        "Risk table %s: %s rows, %s assessed (%s ids)",
        status["file"],
        status["rows"],
        status["assessed_rows"],
        status["id_scheme"],
    )


@contextlib.asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    production.check(settings)  # CIVIX_ENV=production refuses development defaults
    task = asyncio.create_task(_warm_road_network())
    # Re-check open trips regularly (closures that start or end on their own).
    checks = asyncio.create_task(get_routing_service().run_live_checks())
    get_routing_service().live.start()  # hear about trip changes made by other API processes
    yield
    task.cancel()
    checks.cancel()
    get_routing_service().live.stop()


DESCRIPTION = (
    "Civix AI — urban civic intelligence platform. "
    "Phase 0A foundation: observations, incidents, urban state and external "
    "data provenance, with async PostGIS persistence."
)


def create_app() -> FastAPI:
    """Construct and configure the FastAPI application."""
    app = FastAPI(
        title=settings.app_name,
        description=DESCRIPTION,
        version="0.1.0",
        openapi_url=f"{settings.api_v1_prefix}/openapi.json",
        lifespan=lifespan,
    )

    @app.exception_handler(TripStoreError)
    async def trip_store_down(_: Request, __: TripStoreError) -> JSONResponse:
        # Open trips live in Redis. If it is down we say so; we never fall back to memory.
        return JSONResponse(
            status_code=503,
            content={
                "detail": {
                    "code": "TRIP_STORE_UNAVAILABLE",
                    "message": "Live trips are temporarily unavailable.",
                }
            },
        )

    @app.exception_handler(Exception)
    async def unexpected(request: Request, exc: Exception) -> JSONResponse:
        # Logged in full on the server; the caller never sees a stack trace or message.
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(
            status_code=500,
            content={"detail": {"code": "INTERNAL_ERROR", "message": "Something went wrong."}},
        )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allow_origins,
        allow_credentials=settings.cors_allow_credentials,
        allow_methods=settings.cors_allow_methods,
        allow_headers=settings.cors_allow_headers,
    )

    @app.middleware("http")
    async def security_headers(request: Request, call_next: object) -> Response:
        response = await call_next(request)  # type: ignore[operator]
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(self)"
        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        return cast(Response, response)

    app.include_router(health.router)
    app.include_router(incidents.router, prefix=settings.api_v1_prefix)
    # /observations/mine must be registered before /observations/{observation_id}.
    app.include_router(my_reports.router, prefix=settings.api_v1_prefix)
    app.include_router(observations.router, prefix=settings.api_v1_prefix)
    app.include_router(core_observations.router, prefix=settings.api_v1_prefix)
    app.include_router(operations.router, prefix=settings.api_v1_prefix)
    app.include_router(duplicates.router, prefix=settings.api_v1_prefix)
    app.include_router(reporter_response.router, prefix=settings.api_v1_prefix)
    app.include_router(responsible_office.router, prefix=settings.api_v1_prefix)
    app.include_router(complaints.router, prefix=settings.api_v1_prefix)
    app.include_router(map_products.router, prefix=settings.api_v1_prefix)
    app.include_router(media.router, prefix=settings.api_v1_prefix)
    app.include_router(public.router, prefix=settings.api_v1_prefix)
    app.include_router(open311.router, prefix=settings.api_v1_prefix)
    app.include_router(ward_scoreboard.router, prefix=settings.api_v1_prefix)
    app.include_router(routing_actions.router, prefix=settings.api_v1_prefix)
    app.include_router(environment.router, prefix=settings.api_v1_prefix)
    app.include_router(gis.router, prefix=settings.api_v1_prefix)
    app.include_router(routing.router, prefix=settings.api_v1_prefix)
    app.include_router(after_photo.router, prefix=settings.api_v1_prefix)
    app.include_router(alerts.router, prefix=settings.api_v1_prefix)
    app.include_router(replay.router, prefix=settings.api_v1_prefix)
    app.include_router(official_auth.router, prefix=settings.api_v1_prefix)
    app.include_router(road_updates.router, prefix=settings.api_v1_prefix)
    app.include_router(places.router, prefix=settings.api_v1_prefix)
    app.include_router(overview.router, prefix=settings.api_v1_prefix)
    app.include_router(municipalities.router, prefix=settings.api_v1_prefix)
    app.include_router(me.router, prefix=settings.api_v1_prefix)
    app.include_router(report_assist.router, prefix=settings.api_v1_prefix)
    app.include_router(staff_work.router, prefix=settings.api_v1_prefix)
    app.include_router(staff_events.router, prefix=settings.api_v1_prefix)
    app.include_router(road_clearance.router, prefix=settings.api_v1_prefix)
    app.include_router(area_alerts.router, prefix=settings.api_v1_prefix)
    app.include_router(staff_analytics.router, prefix=settings.api_v1_prefix)
    app.include_router(admin.router, prefix=settings.api_v1_prefix)
    app.include_router(content.router, prefix=settings.api_v1_prefix)
    app.include_router(public_incidents.router, prefix=settings.api_v1_prefix)

    return app


app = create_app()
