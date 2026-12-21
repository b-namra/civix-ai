"""Start-up checks for a production deployment (``CIVIX_ENV=production``).

The API refuses to start, with every problem listed, if a production server still
has a development default: a known password, an open CORS list, a missing secret,
development accounts or demo data shown as real.
"""

from __future__ import annotations

from app.infrastructure.config import Settings

#: Values that appear in the repository's examples and defaults.
KNOWN_DEFAULTS = {"civix", "change-me-locally", "replace-this-minio-password", "changeme", ""}


def production_problems(config: Settings) -> list[str]:
    if config.civix_env != "production":
        return []
    problems: list[str] = []
    if "*" in config.cors_allow_origins:
        problems.append("CORS_ALLOW_ORIGINS must list the app's own origins, not '*'.")
    url = config.database_url or ""
    if config.postgres_password in KNOWN_DEFAULTS and (not url or ":civix@" in url):
        problems.append("The database password is a development default.")
    if ":civix@" in url:
        problems.append("DATABASE_URL uses the development password.")
    if (config.s3_secret_key or "") in KNOWN_DEFAULTS:
        problems.append("S3_SECRET_KEY is missing or a development default.")
    if not config.report_hash_secret or len(config.report_hash_secret) < 32:
        problems.append("REPORT_HASH_SECRET must be set (at least 32 characters).")
    if config.allow_dev_officials:
        problems.append("ALLOW_DEV_OFFICIALS must be off.")
    if config.routing_demo_mode:
        problems.append("ROUTING_DEMO_MODE must be off: demo roads would be shown as real.")
    if config.trusted_proxy_hops < 1:
        problems.append(
            "TRUSTED_PROXY_HOPS must be 1 behind the reverse proxy, or every user shares "
            "one address for rate limits."
        )
    return problems


def check(config: Settings) -> None:
    problems = production_problems(config)
    if problems:
        raise RuntimeError("Refusing to start in production:\n- " + "\n- ".join(problems))
