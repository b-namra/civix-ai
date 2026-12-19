"""Prove live rerouting end to end against a running API on the real map.

What it does, in order:

1. Signs in as an official (username and password from the environment).
2. Plans Kalanki → Thapathali by car and opens the trip's event stream, like
   the /route page does.
3. Closes one stretch that lies ahead on that route, as the official.
4. Waits for the warning to arrive on the event stream and records how long
   that took, with the old and new arrival times.
5. Checks a second traveller on the same route who has already passed that
   stretch: they get no warning.
6. Accepts the new route, then ENDS the closure again, so no test closure is
   left behind.

    CIVIX_OFFICIAL_USERNAME=ktm-operator CIVIX_OFFICIAL_PASSWORD=... \\
        uv run python scripts/prove_live_closure.py --api http://localhost:8000/api/v1

Run it only against a development database: it makes a real (short) closure.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

KALANKI = {"lat": 27.6931, "lon": 85.2811}
THAPATHALI = {"lat": 27.6907, "lon": 85.3190}
PREFERRED = "st-42b37dc6f1e2a29a"  # Tripureshwor Marg, used in the step 1 proof


def _summary(route: dict[str, Any]) -> dict[str, Any]:
    return {
        "distance_km": round(route["distance_m"] / 1000, 2),
        "minutes": round(route["duration_seconds"] / 60, 1),
        "arrive_at": route.get("arrive_at"),
    }


def _pick_stretch(route: dict[str, Any]) -> dict[str, Any]:
    """A named stretch roughly in the middle of the trip, well ahead of the start."""
    segments = route["road_segments"]
    for item in segments:
        if item["physical_segment_id"] == PREFERRED:
            return dict(item)
    total = sum(s["length_m"] for s in segments)
    walked = 0.0
    for item in segments:
        walked += item["length_m"]
        if walked > total * 0.5 and item["name"] and item["length_m"] > 100:
            return dict(item)
    raise SystemExit("No suitable stretch on the route.")


async def _events(
    client: httpx.AsyncClient, url: str, sink: asyncio.Queue[tuple[float, dict[str, Any]]]
) -> None:
    async with client.stream("GET", url, timeout=None) as response:
        event = None
        async for line in response.aiter_lines():
            if line.startswith("event:"):
                event = line.split(":", 1)[1].strip()
            elif line.startswith("data:") and event == "status":
                await sink.put((time.perf_counter(), json.loads(line.split(":", 1)[1])))


async def main(api: str, out: Path) -> dict[str, Any]:
    username = os.environ.get("CIVIX_OFFICIAL_USERNAME")
    password = os.environ.get("CIVIX_OFFICIAL_PASSWORD")
    if not username or not password:
        raise SystemExit("Set CIVIX_OFFICIAL_USERNAME and CIVIX_OFFICIAL_PASSWORD.")
    async with httpx.AsyncClient(base_url=api, timeout=60, trust_env=False) as client:
        login = await client.post(
            "/auth/official/login", json={"username": username, "password": password}
        )
        login.raise_for_status()
        auth = {"Authorization": f"Bearer {login.json()['token']}"}

        plan = await client.post(
            "/routes/plan",
            json={
                "origin": KALANKI,
                "destination": THAPATHALI,
                "vehicle": "CAR",
                "mode": "FASTEST",
            },
        )
        plan.raise_for_status()
        before = plan.json()
        stretch = _pick_stretch(before)

        # A second traveller on the same route, already past the stretch we'll close.
        second = await client.post(
            "/routes/plan",
            json={
                "origin": KALANKI,
                "destination": THAPATHALI,
                "vehicle": "CAR",
                "mode": "FASTEST",
            },
        )
        second.raise_for_status()
        passed = second.json()
        lon, lat = passed["geometry"]["coordinates"][-3]  # near the destination
        moved = await client.post(f"/routes/{passed['id']}/position", json={"lat": lat, "lon": lon})
        moved.raise_for_status()

        events: asyncio.Queue[tuple[float, dict[str, Any]]] = asyncio.Queue()
        reader = asyncio.create_task(_events(client, f"/routes/{before['id']}/events", events))
        _, first = await asyncio.wait_for(events.get(), 30)
        assert first["state"] == "OK" and first["proposal"] is None, first

        update_id = None
        try:
            sent = time.perf_counter()
            created = await client.post(
                "/official/road-updates",
                headers=auth,
                json={
                    "kind": "CLOSED",
                    "cause": "CONSTRUCTION",
                    "segments": [{"stretch_id": stretch["physical_segment_id"]}],
                    "expected_end_at": (datetime.now(tz=UTC) + timedelta(hours=1)).isoformat(),
                    "note": "Development test of live rerouting; ended by the script.",
                },
            )
            saved = time.perf_counter()
            created.raise_for_status()
            update_id = created.json()["id"]
            version = created.json()["version"]

            while True:
                arrived, status = await asyncio.wait_for(events.get(), 30)
                if status["proposal"]:
                    break
            proposal = status["proposal"]
            behind = await client.get(f"/routes/{passed['id']}/live")
            behind.raise_for_status()
            behind_status = behind.json()
            accepted = await client.post(
                f"/routes/{before['id']}/accept", json={"proposal_id": proposal["id"]}
            )
            accepted.raise_for_status()
            after = accepted.json()["route"]
            uses_closed = any(
                s["physical_segment_id"] == stretch["physical_segment_id"]
                for s in after["road_segments"]
            )
        finally:
            if update_id:
                ended = await client.post(
                    f"/official/road-updates/{update_id}/end",
                    headers=auth,
                    json={"version": version, "reason": "End of the live rerouting test"},
                )
                ended.raise_for_status()
            reader.cancel()

    result = {
        "trip": "Kalanki → Thapathali by car",
        "closed_stretch": {
            "stretch_id": stretch["physical_segment_id"],
            "road": stretch["name"],
            "length_m": round(stretch["length_m"]),
        },
        "before": _summary(before),
        "warning": {
            "kind": proposal["kind"],
            "message": proposal["message"],
            "old_eta": proposal["old_eta"],
            "new_eta": proposal["new_eta"],
            "seconds_after_save_returned": round(arrived - saved, 3),
            "seconds_after_request_sent": round(arrived - sent, 3),
            "server_check_ms": status["check_ms"],
        },
        "after": {**_summary(after), "uses_closed_stretch": uses_closed},
        "traveller_already_past_the_stretch": {
            "state": behind_status["state"],
            "warned": behind_status["proposal"] is not None,
        },
        "closure_ended_afterwards": True,
        "note": "Times are estimates from configured road speeds, not live traffic.",
    }
    out.mkdir(parents=True, exist_ok=True)
    (out / "live-closure-proof.json").write_text(json.dumps(result, indent=2) + "\n")
    (out / "live-closure-routes.json").write_text(
        json.dumps({"before": before["geometry"], "after": after["geometry"]}) + "\n"
    )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--api", default="http://localhost:8000/api/v1")
    parser.add_argument("--out", type=Path, default=Path("data/generated/live-closure"))
    args = parser.parse_args()
    try:
        print(json.dumps(asyncio.run(main(args.api, args.out)), indent=2))
    except httpx.HTTPStatusError as exc:
        sys.exit(f"{exc.request.method} {exc.request.url} failed: {exc.response.text}")
