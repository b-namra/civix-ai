"""Production start-up checks, no stack traces in answers, CORS, and the production stack."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from app.infrastructure.config import Settings
from app.infrastructure.production import check, production_problems

GOOD = {
    "civix_env": "production",
    "cors_allow_origins": ["https://civix.example.org"],
    "DATABASE_URL": "postgresql+asyncpg://civix:a-long-real-password@db:5432/civix",
    "postgres_password": "a-long-real-password",
    "s3_secret_key": "a-long-real-minio-password",
    "report_hash_secret": "x" * 40,
    "trusted_proxy_hops": 1,
}


def test_a_production_server_with_real_settings_starts() -> None:
    assert production_problems(Settings(**GOOD)) == []
    check(Settings(**GOOD))
    assert production_problems(Settings(civix_env="development")) == []  # dev is untouched


@pytest.mark.parametrize(
    ("change", "word"),
    [
        ({"cors_allow_origins": ["*"]}, "CORS"),
        ({"DATABASE_URL": "postgresql+asyncpg://civix:civix@db/civix"}, "DATABASE_URL"),
        ({"s3_secret_key": "change-me-locally"}, "S3_SECRET_KEY"),
        ({"report_hash_secret": None}, "REPORT_HASH_SECRET"),
        ({"allow_dev_officials": True}, "ALLOW_DEV_OFFICIALS"),
        ({"routing_demo_mode": True}, "ROUTING_DEMO_MODE"),
        ({"trusted_proxy_hops": 0}, "TRUSTED_PROXY_HOPS"),
    ],
)
def test_each_development_default_stops_production(change: dict[str, object], word: str) -> None:
    config = Settings(**(GOOD | change))
    assert any(word in problem for problem in production_problems(config))
    with pytest.raises(RuntimeError, match="Refusing to start in production"):
        check(config)


@pytest.mark.asyncio
async def test_an_unexpected_error_answers_without_a_stack_trace() -> None:
    from app.api.main import create_app

    app = create_app()

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("secret detail: password=hunter2 at /srv/app/x.py line 3")

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/boom")
    assert response.status_code == 500
    assert response.json() == {
        "detail": {"code": "INTERNAL_ERROR", "message": "Something went wrong."}
    }
    assert "hunter2" not in response.text and "Traceback" not in response.text


@pytest.mark.asyncio
async def test_cors_answers_only_the_listed_origins(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.api.main import create_app
    from app.infrastructure.config import settings

    monkeypatch.setattr(settings, "cors_allow_origins", ["https://civix.example.org"])
    app = create_app()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        ours = await client.options(
            "/health",
            headers={"Origin": "https://civix.example.org", "Access-Control-Request-Method": "GET"},
        )
        theirs = await client.options(
            "/health",
            headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
        )
    assert ours.headers.get("access-control-allow-origin") == "https://civix.example.org"
    assert "access-control-allow-origin" not in theirs.headers


def test_the_production_stack_has_no_default_secrets_and_checks_its_health() -> None:
    yaml = pytest.importorskip("yaml")
    text = Path("deploy/docker-compose.prod.yml").read_text(encoding="utf-8")
    compose = yaml.safe_load(text)
    services = compose["services"]
    assert all(s.get("profiles") == ["prod"] for s in services.values())
    for name in ("db", "redis", "minio", "api", "worker"):
        assert "healthcheck" in services[name], name
        assert services[name]["restart"] == "unless-stopped"
    published = {n: s["ports"] for n, s in services.items() if s.get("ports")}
    assert published == {"api": ["127.0.0.1:8000:8000"]}  # only the API, only to the proxy
    for secret in ("POSTGRES_PASSWORD", "MINIO_ROOT_PASSWORD", "REPORT_HASH_SECRET"):
        assert f"${{{secret}:?" in text and f"${{{secret}:-" not in text
    assert compose["x-env"]["CIVIX_ENV"] == "production"
    assert "change-me" not in text and ":-civix}@" not in text
    dockerfile = Path("Dockerfile.prod").read_text(encoding="utf-8")
    assert "USER civix" in dockerfile and "HEALTHCHECK" in dockerfile
    assert "CIVIX_ENV=production" in dockerfile and ".onnx" not in dockerfile
