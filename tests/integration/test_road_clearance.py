# ruff: noqa: F811  (the `world` fixture is imported from the road-update tests)
"""Staff mark a reported road clear, with a reason and expiry, shown in the evidence."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import select

from app.domain.core_models import AuditLog
from app.domain.enums import UserRole
from app.infrastructure.config import settings
from app.roadevidence.store import SqlClearances
from tests.integration.test_phase_d_gate import _citizen, _observe
from tests.integration.test_road_updates_api import World, _closure, _main, world  # noqa: F401

pytestmark = pytest.mark.asyncio


async def _verdict(world: World, stretch: str) -> dict[str, Any]:
    response = await world.client.get(f"/api/v1/routing/stretches/{stretch}/assessment")
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


async def test_staff_clear_a_likely_blocked_road_until_they_end_it(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "trusted_proxy_hops", 1)
    board = world.service.evidence_board
    board.clearances = SqlClearances(world.factory)
    _, _, bc, cd = _main()
    for address in ("10.0.0.1", "10.0.0.2"):
        await _observe(world, await _citizen(world, age_days=30), address=address)
    assert (await _verdict(world, bc))["status"] == "LIKELY_BLOCKED"

    url = "/api/v1/official/road-clearances"
    body = {"stretch_ids": [bc], "reason": "Crew removed the fallen tree", "hours": 4}
    viewer = await world.token(UserRole.MUNICIPAL_VIEWER)
    assert (await world.client.post(url, json=body, headers=viewer)).status_code == 403
    operator = await world.token(UserRole.MUNICIPAL_OPERATOR)
    too_long = await world.client.post(url, json={**body, "hours": 100}, headers=operator)
    assert too_long.status_code == 422
    unknown = await world.client.post(url, json={**body, "stretch_ids": ["nope"]}, headers=operator)
    assert unknown.status_code == 404

    made = await world.client.post(url, json=body, headers=operator)
    assert made.status_code == 201, made.text
    [result] = made.json()["clearances"]
    assert result["before"]["status"] == "LIKELY_BLOCKED"
    assert result["after"]["status"] == "OPEN"
    clearance_id = result["clearance"]["id"]
    public = await _verdict(world, bc)
    assert public["status"] == "OPEN"
    assert public["reasons"][0]["code"] == "STAFF_CHECKED_CLEAR"
    assert public["reasons"][0]["ref"] == clearance_id
    await board.refresh()
    assert [e for e in board.effects() if e.stretch_id == bc] == []  # no reported slowdown

    evidence = await world.client.get(f"/api/v1/official/roads/{bc}/evidence", headers=viewer)
    assert evidence.status_code == 200, evidence.text
    detail = evidence.json()
    assert detail["clearance"]["id"] == clearance_id and detail["clearance"]["active"]
    assert [i["not_counted_because"] for i in detail["items"]] == ["BEFORE_STAFF_CHECK"] * 2
    assert all(i["signed_in"] and i["account_age_days"] >= 29 for i in detail["items"])
    assert all("reporter" not in i and "source_key" not in i for i in detail["items"])

    closure = await world.client.post(
        "/api/v1/official/road-updates", json=_closure(cd), headers=operator
    )
    assert closure.status_code in (200, 201), closure.text
    held = await world.client.post(url, json={**body, "stretch_ids": [cd]}, headers=operator)
    assert held.status_code == 409 and held.json()["detail"]["code"] == "OFFICIAL_UPDATE_APPLIES"

    ended = await world.client.post(
        f"{url}/{clearance_id}/end", json={"reason": "More reports came in"}, headers=operator
    )
    assert ended.status_code == 200, ended.text
    assert ended.json()["after"]["status"] == "LIKELY_BLOCKED"
    again = await world.client.post(f"{url}/{clearance_id}/end", json={}, headers=operator)
    assert again.status_code == 409
    assert (await world.client.get(url, headers=viewer)).json() == []
    async with world.factory() as db:
        actions = (
            await db.scalars(
                select(AuditLog.action).where(AuditLog.action.like("road.clearance.%"))
            )
        ).all()
    assert sorted(actions) == ["road.clearance.create", "road.clearance.end"]
