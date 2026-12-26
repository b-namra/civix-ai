"""Checks on what the app recorded about a report photo, and refusing impossible values."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

from app.application.core_schemas import ObservationCreate, PhotoCaptureIn
from app.photocapture.capture import checks, distance_m, full_view, public_view, time_check

NOW = datetime(2026, 12, 26, 6, 0, tzinfo=UTC)
PHOTO = "11111111-1111-1111-1111-111111111111"


def _report(**capture: Any) -> ObservationCreate:
    return ObservationCreate(
        latitude=27.7,
        longitude=85.3,
        observed_at=NOW,
        media_asset_ids=[PHOTO],
        media_capture=[{"media_asset_id": PHOTO, **capture}],
    )


@pytest.mark.timeout(10)
def test_old_apps_send_nothing_and_count_as_upload() -> None:
    report = ObservationCreate(latitude=27.7, longitude=85.3, observed_at=NOW)
    assert report.media_capture == [] and report.sent_later is False
    assert PhotoCaptureIn(media_asset_id=PHOTO).source == "upload"


@pytest.mark.timeout(10)
@pytest.mark.parametrize(
    "capture",
    [
        {"source": "camera"},
        {"captured_at": "2026-12-26T11:40:00"},  # no offset
        {"captured_at": "yesterday"},
        {"latitude": 91, "longitude": 85.3},
        {"latitude": 27.7, "longitude": -181},
        {"latitude": 27.7},  # half a position
        {"latitude": 0, "longitude": 0},  # no fix
        {"latitude": 27.7, "longitude": 85.3, "accuracy_m": 0},
        {"latitude": 27.7, "longitude": 85.3, "accuracy_m": -5},
        {"latitude": 27.7, "longitude": 85.3, "accuracy_m": 100_001},
        {"accuracy_m": 10},  # accuracy of no position
        {"heading": 360},
        {"heading": -1},
        {"latitude": float("nan"), "longitude": 85.3},
        {"surprise": 1},
    ],
)
def test_impossible_values_are_refused(capture: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        _report(**capture)


@pytest.mark.timeout(10)
def test_captures_must_name_the_reports_own_photos_once() -> None:
    with pytest.raises(ValidationError):
        ObservationCreate(
            latitude=27.7,
            longitude=85.3,
            observed_at=NOW,
            media_asset_ids=[PHOTO],
            media_capture=[{"media_asset_id": "someone-elses-photo"}],
        )
    with pytest.raises(ValidationError):
        ObservationCreate(
            latitude=27.7,
            longitude=85.3,
            observed_at=NOW,
            media_asset_ids=[PHOTO],
            media_capture=[{"media_asset_id": PHOTO}, {"media_asset_id": PHOTO}],
        )


@pytest.mark.timeout(10)
def test_a_wrong_clock_is_kept_not_refused() -> None:
    far_future = _report(captured_at="2031-01-01T00:00:00+05:45")
    assert far_future.media_capture[0].captured_at is not None
    edge = _report(latitude=-90, longitude=180, accuracy_m=100_000, heading=359.9)
    assert edge.media_capture[0].heading == 359.9


@pytest.mark.timeout(10)
def test_time_check() -> None:
    assert time_check(None, NOW, False) == "unknown"
    assert time_check(NOW - timedelta(minutes=10), NOW, False) == "ok"
    assert time_check(NOW + timedelta(minutes=9), NOW, False) == "ok"  # clocks drift both ways
    assert time_check(NOW - timedelta(minutes=11), NOW, False) == "mismatch"
    assert time_check(NOW - timedelta(hours=5), NOW, True) == "sent_later"
    # Sent later explains an older photo, never one from the future.
    assert time_check(NOW + timedelta(hours=5), NOW, True) == "mismatch"


@pytest.mark.timeout(10)
def test_distance_and_far_from_pin() -> None:
    # 0.001 degrees of latitude is about 111 m.
    assert distance_m(27.7, 85.3, 27.701, 85.3) == pytest.approx(111.2, abs=0.5)

    def far(accuracy: float | None, lat: float = 27.701) -> bool:
        return checks(
            captured_at=None,
            latitude=lat,
            longitude=85.3,
            accuracy_m=accuracy,
            received_at=NOW,
            sent_later=False,
            pin_latitude=27.7,
            pin_longitude=85.3,
        ).far_from_pin

    assert far(None) is True  # 111 m > 100 m
    assert far(15) is False  # 111 m < 100 m + 15 m
    assert far(5) is True
    assert far(None, lat=27.7008) is False  # about 89 m
    no_position = checks(
        captured_at=NOW,
        latitude=None,
        longitude=None,
        accuracy_m=None,
        received_at=NOW,
        sent_later=False,
        pin_latitude=27.7,
        pin_longitude=85.3,
    )
    assert (no_position.distance_m, no_position.far_from_pin) == (None, False)


def _link(**values: Any) -> SimpleNamespace:
    base: dict[str, Any] = {
        "capture_source": "in_app",
        "captured_at": datetime(2026, 12, 25, 18, 30, tzinfo=UTC),  # 26 Dec in Kathmandu
        "received_at": datetime(2026, 12, 25, 18, 32, tzinfo=UTC),
        "capture_latitude": 27.701,
        "capture_longitude": 85.3,
        "capture_accuracy_m": 8.0,
        "capture_heading": 90.0,
        "capture_time_check": "ok",
        "capture_distance_m": 111.19,
        "capture_far_from_pin": True,
        "capture_road_name": "Bagmati Road",
        "capture_ward_id": None,
    }
    return SimpleNamespace(**(base | values))


@pytest.mark.timeout(10)
def test_views() -> None:
    full = full_view(_link(), {})
    assert full["basis"] == "RECORDED_BY_APP"
    assert full["position"] == {"latitude": 27.701, "longitude": 85.3, "accuracy_m": 8.0}
    assert full["checks"] == {
        "time_ok": True,
        "time_check": "ok",
        "distance_m": 111.2,
        "far_from_pin": True,
    }
    assert full_view(_link(capture_time_check="unknown"), {})["checks"]["time_ok"] is None
    assert full_view(_link(capture_time_check="mismatch"), {})["checks"]["time_ok"] is False
    shown = public_view(_link())
    assert shown == {"taken_on": datetime(2026, 12, 26).date(), "road_name": "Bagmati Road"}
    assert public_view(_link(captured_at=None, capture_road_name=None)) == {
        "taken_on": None,
        "road_name": None,
    }
