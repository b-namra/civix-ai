"""FastAPI application entrypoint for the Civix AI platform (Phase 0A)."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import environment, gis, health, incidents, observations, routing
from app.infrastructure.config import settings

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
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allow_origins,
        allow_credentials=settings.cors_allow_credentials,
        allow_methods=settings.cors_allow_methods,
        allow_headers=settings.cors_allow_headers,
    )

    app.include_router(health.router)
    app.include_router(incidents.router, prefix=settings.api_v1_prefix)
    app.include_router(observations.router, prefix=settings.api_v1_prefix)
    app.include_router(environment.router, prefix=settings.api_v1_prefix)
    app.include_router(gis.router, prefix=settings.api_v1_prefix)
    app.include_router(routing.router, prefix=settings.api_v1_prefix)

    return app


app = create_app()
