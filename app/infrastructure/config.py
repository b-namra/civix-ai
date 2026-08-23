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
