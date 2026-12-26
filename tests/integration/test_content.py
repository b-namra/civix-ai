# ruff: noqa: F811  (the `world` fixture is imported from the road-update tests)
"""Help and about content from the API, edited by administrators."""

from __future__ import annotations

import pytest

from app.content.defaults import DEFAULTS
from app.domain.enums import UserRole
from tests.integration.test_road_updates_api import World, world  # noqa: F401

pytestmark = pytest.mark.asyncio


def test_the_default_pages_have_matching_languages() -> None:
    for key, page in DEFAULTS.items():
        ids = [s["id"] for s in page["en"]["sections"]]
        assert ids == [s["id"] for s in page["ne"]["sections"]], key
        assert all(
            s["body"] and s["heading"] for lang in ("en", "ne") for s in page[lang]["sections"]
        )


async def test_pages_are_public_and_admins_edit_them(world: World) -> None:
    listed = await world.client.get("/api/v1/content")
    assert listed.status_code == 200
    assert {p["key"] for p in listed.json()} == {"help", "about"}
    page = await world.client.get("/api/v1/content/help")
    assert page.json()["version"] == 0 and page.headers["etag"] == '"help-v0"'
    nepali = (await world.client.get("/api/v1/content/about", params={"lang": "ne"})).json()
    assert set(nepali) == {"key", "version", "updated_at", "ne"}
    assert (await world.client.get("/api/v1/content/nope")).status_code == 404

    body = {
        "en": {
            "title": "Help",
            "sections": [{"id": "report", "heading": "Reporting", "body": "Send a photo."}],
        },
        "ne": {
            "title": "सहायता",
            "sections": [{"id": "report", "heading": "रिपोर्ट", "body": "फोटो पठाउनुहोस्।"}],
        },
        "reason": "Shorter text",
    }
    supervisor = await world.token(UserRole.MUNICIPAL_SUPERVISOR)
    assert (
        await world.client.put("/api/v1/admin/content/help", json=body, headers=supervisor)
    ).status_code == 403
    admin = await world.token(UserRole.SYSTEM_ADMIN, municipality=None)
    mismatched = {
        **body,
        "ne": {**body["ne"], "sections": [{"id": "other", "heading": "x", "body": "y"}]},
    }
    assert (
        await world.client.put("/api/v1/admin/content/help", json=mismatched, headers=admin)
    ).status_code == 422
    saved = await world.client.put("/api/v1/admin/content/help", json=body, headers=admin)
    assert saved.status_code == 200, saved.text
    assert saved.json()["version"] == 1
    shown = (await world.client.get("/api/v1/content/help")).json()
    assert shown["version"] == 1 and shown["en"]["sections"][0]["body"] == "Send a photo."

    reset = await world.client.post("/api/v1/admin/content/help/reset", headers=admin)
    assert reset.json()["version"] == 2
    back = (await world.client.get("/api/v1/content/help")).json()
    assert back["en"] == DEFAULTS["help"]["en"]
    history = (await world.client.get("/api/v1/admin/content/help/history", headers=admin)).json()
    assert [h["version"] for h in history] == [2, 1]
    trail = (
        await world.client.get(
            "/api/v1/admin/audit", params={"action": "admin.content"}, headers=admin
        )
    ).json()
    assert sorted(e["action"] for e in trail["entries"]) == [
        "admin.content.edit",
        "admin.content.reset",
    ]
