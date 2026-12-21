"""Alert templates (English and Nepali), the push interface, the live hub and CAP 1.2."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from lxml import etree

from app.alerts import cap, templates
from app.alerts.live import AlertHub
from app.alerts.push import LogPush, NoPush, PushMessage, push_delivery
from app.infrastructure.config import settings

SCHEMA = etree.XMLSchema(etree.parse(str(Path(__file__).parents[1] / "fixtures/cap/CAP-v1.2.xsd")))
CAP = "{urn:oasis:names:tc:emergency:cap:1.2}"


def validate(element: etree._Element) -> None:
    if not SCHEMA.validate(element):
        raise AssertionError(str(SCHEMA.error_log))


def test_road_templates_say_who_the_news_comes_from_in_both_languages() -> None:
    blocked = templates.road_status(
        "LIKELY_BLOCKED", kind="TRIP", name="Office", roads=["Ring Road"]
    )
    assert blocked.title_en == "Road likely blocked: Ring Road"
    assert "not an official closure" in blocked.body_en
    assert "आधिकारिक बन्द होइन" in blocked.body_ne and "यात्रा “Office”" in blocked.body_ne

    closed = templates.road_status("CLOSED", kind="AREA", name="Home", roads=[])
    assert closed.title_en == "Road closed: Home"  # no road name: the area's name
    assert closed.title_ne == "सडक बन्द: Home" and "क्षेत्र “Home”" in closed.body_ne

    with pytest.raises(ValueError):
        templates.road_status("CAUTION", kind="AREA", name="Home", roads=[])


def test_rain_template_is_a_heuristic_with_nepali_digits() -> None:
    text = templates.rain(kind="AREA", name="Home", mm=34.6, hours=3, threshold_mm=30)
    assert "35 mm" in text.body_en and "3 hours" in text.body_en
    assert "reporting-rate heuristic, not a flood forecast" in text.body_en
    assert "३५ मिमि" in text.body_ne and "३ घण्टामा" in text.body_ne and "३० मिमि" in text.body_ne
    assert "पूर्वानुमान होइन" in text.body_ne
    assert templates.nepali_digits(2024) == "२०२४"


def test_push_is_an_interface_with_log_and_off_only(monkeypatch: pytest.MonkeyPatch) -> None:
    message = PushMessage("u", "a", "t", "शी", "b", "मु")
    log = LogPush()
    assert asyncio.run(log.send(message)) == "LOGGED" and log.sent == [message]
    assert asyncio.run(NoPush().send(message)) == "DISABLED"
    monkeypatch.setattr(settings, "alerts_push_provider", "none")
    assert isinstance(push_delivery(), NoPush)
    monkeypatch.setattr(settings, "alerts_push_provider", "log")
    assert isinstance(push_delivery(), LogPush)


def test_hub_reaches_the_person_and_the_trip_stream_only() -> None:
    async def scenario() -> None:
        hub = AlertHub()
        mine = hub.subscribe(user_id="u1")
        trip = hub.subscribe(trip_id="t1")
        other = hub.subscribe(user_id="u2")
        await hub.publish({"user_id": "u1", "trip_id": "t1", "alert": {"id": "a"}})
        assert mine.get_nowait()["alert"]["id"] == "a"
        assert trip.get_nowait()["alert"]["id"] == "a"
        assert other.empty()
        hub.unsubscribe(mine)
        await hub.publish({"user_id": "u1", "trip_id": None, "alert": {"id": "b"}})
        assert mine.empty()

    asyncio.run(scenario())


def _closure(**extra: object) -> SimpleNamespace:
    now = datetime(2026, 12, 19, 10, 0, tzinfo=UTC)
    values = {
        "id": uuid.uuid4(),
        "version": 2,
        "kind": "CLOSED",
        "cause": "CONSTRUCTION",
        "road_names": ["Teku Road"],
        "geometry": {"type": "LineString", "coordinates": [[85.30, 27.70], [85.31, 27.71]]},
        "starts_at": now,
        "updated_at": now + timedelta(minutes=5),
        "expected_end_at": now + timedelta(hours=6),
        "note": "Internal: crew lead's phone number",
    }
    values.update(extra)
    return SimpleNamespace(**values)


def test_a_road_closure_is_valid_cap_in_english_and_nepali_without_the_note() -> None:
    message = cap.from_road_closure(_closure(), sender="civix.test", sender_name="Civix test")
    element = etree.fromstring(cap.cap_xml(message))
    validate(element)
    assert element.findtext(f"{CAP}sent") == "2026-12-19T10:05:00+00:00"
    languages = [i.findtext(f"{CAP}language") for i in element.iter(f"{CAP}info")]
    assert languages == ["en", "ne"]
    polygon = element.find(f".//{CAP}polygon").text.split()  # type: ignore[union-attr]
    assert len(polygon) == 5 and polygon[0] == polygon[-1]
    assert b"phone" not in cap.cap_xml(message)  # notes are not public


def test_an_incident_alert_and_the_feed_validate() -> None:
    from shapely.geometry import Point

    published = datetime(2026, 12, 19, 9, 0, 0, 123000, tzinfo=UTC)
    alert = SimpleNamespace(
        id=uuid.uuid4(),
        geographic_target=None,
        draft_text="Water main burst near Thapathali. Avoid the area.",
        severity=0.85,
        expires_at=None,
        published_at=published,
    )
    incident = SimpleNamespace(canonical_category="WATER_SUPPLY")
    message = cap.from_incident_alert(
        alert, incident, "Kathmandu", sender="civix.test", sender_name="Civix test"
    )
    validate(etree.fromstring(cap.cap_xml(message)))
    assert cap.shape_area(Point(85.3, 27.7)) == (None, "27.700000,85.300000 0.5")

    feed = etree.fromstring(
        cap.atom_feed(
            [message, cap.from_road_closure(_closure(), sender="s", sender_name="n")],
            feed_id="urn:test",
            self_url="http://testserver/api/v1/alerts/cap.xml",
            now=published,
        )
    )
    alerts = list(feed.iter(f"{CAP}alert"))
    assert len(alerts) == 2
    for element in alerts:
        validate(element)
    assert cap.severity_word(0.85) == "Severe" and cap.severity_word(None) == "Unknown"
