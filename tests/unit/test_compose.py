"""docker-compose.yml: no identity-proxy secret, and the worker runs the rain job too."""

from __future__ import annotations

from pathlib import Path


def test_compose_no_longer_passes_the_identity_proxy_secret() -> None:
    compose = Path("docker-compose.yml").read_text(encoding="utf-8")
    assert "IDENTITY_PROXY" not in compose
    assert "-A app.celery_entry.celery_app" in compose
    assert "CIVIX_DAMAGE_MODEL" in compose and ":/models:ro" in compose
