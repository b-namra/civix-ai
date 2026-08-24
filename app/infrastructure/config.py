"""Application configuration.

Centralizes all runtime settings using ``pydantic-settings``. Secrets are never
hard-coded; they are read from the environment or a local ``.env`` file which is
excluded from version control (see ``.gitignore``).

The canonical connection string is ``DATABASE_URL``. For convenience it can be
derived from the individual ``POSTGRES_*`` variables when ``DATABASE_URL`` is not
explicitly provided.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration for the Civix platform."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    #: Explicit async SQLAlchemy URL. If unset, built from POSTGRES_* below.
    database_url: str | None = Field(default=None, alias="DATABASE_URL")

    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_user: str = "civix"
    postgres_password: str = "civix"
    postgres_db: str = "civix"

    #: Schema used for PostGIS/domain tables.
    db_schema: str = "public"

    #: CORS configuration.
    cors_allow_origins: list[str] = Field(default_factory=lambda: ["*"])
    cors_allow_credentials: bool = False
    cors_allow_methods: list[str] = Field(default_factory=lambda: ["*"])
    cors_allow_headers: list[str] = Field(default_factory=lambda: ["*"])

    #: Application metadata.
    app_name: str = "Civix AI Platform"
    api_v1_prefix: str = "/api/v1"

    #: Trusted OIDC identity-proxy boundary. Municipality APIs reject direct
    #: role headers unless this secret matches the proxy configuration.
    identity_proxy_shared_secret: str | None = None

    #: Upload/object storage and background processing.
    max_upload_bytes: int = 25 * 1024 * 1024
    allowed_upload_mime_types: list[str] = Field(
        default_factory=lambda: ["image/jpeg", "image/png", "video/mp4"]
    )
    redis_url: str = "redis://localhost:6379/0"
    s3_endpoint_url: str = "http://localhost:9000"
    s3_bucket_private: str = "civix-private"
    s3_bucket_public: str = "civix-public"
    s3_access_key: str | None = None
    s3_secret_key: str | None = None

    #: Phase 2 routing prototype parameters. These are operational defaults,
    #: not scientifically calibrated safety coefficients.
    routing_demo_mode: bool = True
    routing_max_snap_distance_m: float = 1_500.0
    routing_safety_buffer_m: float = 20.0
    routing_max_hazard_retries: int = 6
    routing_default_evidence_ttl_minutes: int = 120
    routing_trusted_closure_confidence: float = 0.9
    routing_bounds: dict[str, float] = Field(
        default_factory=lambda: {
            "west": 85.26,
            "south": 27.65,
            "east": 85.40,
            "north": 27.75,
        }
    )
    routing_condition_multipliers: dict[str, float] = Field(
        default_factory=lambda: {
            "PASSABLE": 0.92,
            "SHALLOW": 2.5,
            "DIFFICULT": 6.0,
            "DANGEROUS": 15.0,
            "IMPASSABLE": 1_000_000.0,
        }
    )
    routing_default_speeds_kph: dict[str, float] = Field(
        default_factory=lambda: {
            "motorway": 60.0,
            "trunk": 50.0,
            "primary": 40.0,
            "secondary": 35.0,
            "tertiary": 30.0,
            "residential": 22.0,
            "service": 15.0,
            "unclassified": 20.0,
        }
    )
    flood_grid_cell_m: float = 400.0
    flood_risk_weights: dict[str, float] = Field(
        default_factory=lambda: {
            "rainfall": 0.50,
            "station_signal": 0.20,
            "river_proximity": 0.18,
            "static_susceptibility": 0.12,
        }
    )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def effective_database_url(self) -> str:
        """Return the async Postgres/PostGIS URL to use.

        Prefers an explicit ``DATABASE_URL``; otherwise constructs one from the
        ``POSTGRES_*`` variables using the ``asyncpg`` driver.
        """
        if self.database_url:
            return self.database_url
        return (
            f"postgresql+asyncpg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def sync_database_url(self) -> str:
        """Synchronous equivalent used by Alembic (prefers psycopg)."""
        url = self.effective_database_url
        if url.startswith("postgresql+asyncpg://"):
            return url.replace("postgresql+asyncpg://", "postgresql+psycopg://", 1)
        if url.startswith("postgresql+psycopg://"):
            return url
        return url.replace("postgresql://", "postgresql+psycopg://", 1)


@lru_cache
def get_settings() -> Settings:
    """Return a cached :class:`Settings` instance."""
    return Settings()


settings = get_settings()
