"""Load test for Civix AI: route planning, the map, report submission, alert streams.

Run it against a **staging** server, never production: it registers test citizens
and files test reports (marked ``LOADTEST`` in their description and source id).

    pip install -r loadtest/requirements.txt
    locust -f loadtest/locustfile.py --host https://staging.example.org \
        --users 200 --spawn-rate 10 --run-time 10m --headless \
        --csv loadtest/results/run1 --html loadtest/results/run1.html

Environment (all optional):

* ``CIVIX_API_PREFIX`` (``/api/v1``)
* ``CIVIX_MUNICIPALITY`` (``KMC``): where test citizens register
* ``CIVIX_STREAM_SECONDS`` (``60``): how long each alert-stream user keeps a stream open
* ``CIVIX_REPORTS`` (``on``): set ``off`` to leave report submission out

Server settings for the run (otherwise the abuse limits, rightly, stop the test):
raise ``REPORTS_PER_ACCOUNT``, ``REPORTS_PER_ADDRESS`` and
``SIGNIN_ATTEMPTS_PER_ADDRESS``, since every simulated user comes from the load
generator's address, or run several generators. Note the values you used in
``docs/load-test.md``.

User mix (weights): travellers 6, map viewers 3, reporters 1, alert listeners 1.
"""

from __future__ import annotations

import os
import random
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from locust import HttpUser, between, events, task

PREFIX = os.environ.get("CIVIX_API_PREFIX", "/api/v1")
MUNICIPALITY = os.environ.get("CIVIX_MUNICIPALITY", "KMC")
STREAM_SECONDS = float(os.environ.get("CIVIX_STREAM_SECONDS", "60"))
REPORTS_ON = os.environ.get("CIVIX_REPORTS", "on") != "off"

#: Places inside the default routing area (Kathmandu, Lalitpur, Bhaktapur edges).
PLACES = [
    (27.7172, 85.3240),  # Ratnapark
    (27.6935, 85.2812),  # Kalanki
    (27.6857, 85.3130),  # Kupondole
    (27.7056, 85.3446),  # Baneshwor
    (27.7215, 85.3620),  # Chabahil
    (27.6780, 85.3480),  # Koteshwor
    (27.6644, 85.3188),  # Lagankhel
    (27.7380, 85.3300),  # Maharajgunj
    (27.6588, 85.2850),  # Kirtipur
    (27.7330, 85.3040),  # Balaju
]
#: Map views: boxes of about 2 to 4 km, as a phone screen shows.
BOXES = [
    (85.30, 27.69, 85.33, 27.72),
    (85.27, 27.68, 85.30, 27.71),
    (85.33, 27.67, 85.36, 27.70),
    (85.31, 27.65, 85.34, 27.68),
]
VEHICLES = ["CAR", "MOTORCYCLE", "FOOT"]
CATEGORIES = ["POTHOLE", "WATERLOGGING", "ILLEGAL_DUMPING", "FALLEN_TREE", "ROAD_DAMAGE"]


def _near(lat: float, lon: float, metres: float = 300) -> tuple[float, float]:
    d = metres / 111_320
    return lat + random.uniform(-d, d), lon + random.uniform(-d, d)


def _register(user: HttpUser) -> str | None:
    """Sign up a throwaway citizen and return its bearer token."""
    name = f"loadtest_{uuid.uuid4().hex[:12]}"
    response = user.client.post(
        f"{PREFIX}/auth/register",
        json={"username": name, "password": uuid.uuid4().hex, "municipality_code": MUNICIPALITY},
        name="auth/register",
    )
    if response.status_code != 201:
        return None
    return str(response.json()["token"])


class Traveller(HttpUser):
    """Plans routes, as the ride-style map does, and sometimes follows one live."""

    weight = 6
    wait_time = between(3, 10)

    @task(5)
    def plan(self) -> None:
        a, b = random.sample(PLACES, 2)
        self.client.post(
            f"{PREFIX}/routes/plan",
            json={
                "origin": {"lat": a[0], "lon": a[1]},
                "destination": {"lat": b[0], "lon": b[1]},
                "vehicle": random.choice(VEHICLES),
                "mode": "FASTEST",
            },
            name="routes/plan",
        )

    @task(1)
    def network(self) -> None:
        self.client.get(f"{PREFIX}/routing/network", name="routing/network")


class MapViewer(HttpUser):
    """Opens the map: official closures, flood-prone roads, public reports, rain."""

    weight = 3
    wait_time = between(2, 8)

    @task(3)
    def closures(self) -> None:
        self.client.get(f"{PREFIX}/road-updates/public", name="road-updates/public")

    @task(3)
    def flood_prone(self) -> None:
        # Needs the flood-prone map layer (PR #22) and a loaded risk table.
        box = ",".join(str(x) for x in random.choice(BOXES))
        self.client.get(
            f"{PREFIX}/routing/flood-prone", params={"bbox": box}, name="routing/flood-prone"
        )

    @task(2)
    def heatmap(self) -> None:
        lat, lon = random.choice(PLACES)
        self.client.get(
            f"{PREFIX}/public/map/heatmap",
            params={"latitude": lat, "longitude": lon},
            name="public/map/heatmap",
        )

    @task(2)
    def nearby(self) -> None:
        lat, lon = random.choice(PLACES)
        self.client.get(
            f"{PREFIX}/public/nearby",
            params={"latitude": lat, "longitude": lon},
            name="public/nearby",
        )

    @task(1)
    def rain(self) -> None:
        self.client.get(f"{PREFIX}/routing/rain", name="routing/rain")


class Reporter(HttpUser):
    """A signed-in citizen filing reports (marked LOADTEST)."""

    weight = 1 if REPORTS_ON else 0
    wait_time = between(20, 60)

    def on_start(self) -> None:
        self.token = _register(self)

    @task
    def report(self) -> None:
        if not self.token:
            self.token = _register(self)
            return
        lat, lon = _near(*random.choice(PLACES))
        body: dict[str, Any] = {
            "source_id": f"LOADTEST-{uuid.uuid4().hex}",
            "category_suggested": random.choice(CATEGORIES),
            "latitude": lat,
            "longitude": lon,
            "observed_at": datetime.now(UTC).isoformat(),
            "description": "LOADTEST report, please ignore.",
        }
        self.client.post(
            f"{PREFIX}/observations",
            json=body,
            headers={"Authorization": f"Bearer {self.token}"},
            name="observations",
        )


class AlertListener(HttpUser):
    """Keeps the alert stream open, as an open app does, and saves an area once."""

    weight = 1
    wait_time = between(1, 5)

    def on_start(self) -> None:
        self.token = _register(self)
        if self.token:
            lat, lon = random.choice(PLACES)
            self.client.post(
                f"{PREFIX}/alerts/subscriptions",
                json={
                    "kind": "AREA",
                    "name": "Load test area",
                    "latitude": lat,
                    "longitude": lon,
                    "radius_m": 1000,
                },
                headers={"Authorization": f"Bearer {self.token}"},
                name="alerts/subscriptions",
            )

    @task
    def stream(self) -> None:
        if not self.token:
            return
        started = time.perf_counter()
        events_seen = 0
        error: Exception | None = None
        try:
            with self.client.get(
                f"{PREFIX}/alerts/events",
                headers={"Authorization": f"Bearer {self.token}", "Accept": "text/event-stream"},
                stream=True,
                timeout=STREAM_SECONDS + 30,
                name="alerts/events (connect)",
                catch_response=True,
            ) as response:
                if response.status_code != 200:
                    response.failure(f"status {response.status_code}")
                    return
                response.success()
                for line in response.iter_lines():
                    if line and line.startswith(b"event:"):
                        events_seen += 1
                    if time.perf_counter() - started > STREAM_SECONDS:
                        break
        except Exception as exc:  # a dropped stream is a result, not a crash
            error = exc
        events.request.fire(
            request_type="SSE",
            name="alerts/events (held)",
            response_time=(time.perf_counter() - started) * 1000,
            response_length=events_seen,
            exception=error,
            context={},
        )
