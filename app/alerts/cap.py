"""CAP 1.2 messages for OFFICIAL alerts only, and an Atom feed of them.

Two official sources, nothing else:

* incident alerts that staff approved and published (``alerts``, state PUBLISHED);
* official road closures in effect now (``road_updates`` of kind CLOSED).

Citizen-report verdicts, photo AI and rain heuristics never appear here. Only public
fields are used: no staff names, no internal notes, no reporter data.
"""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from app.alerts import templates

CAP_NS = "urn:oasis:names:tc:emergency:cap:1.2"
ATOM_NS = "http://www.w3.org/2005/Atom"
ET.register_namespace("", ATOM_NS)
ET.register_namespace("cap", CAP_NS)


def cap_time(value: datetime) -> str:
    """CAP's date format: no fractions, an explicit offset (``2026-12-19T10:00:00+00:00``)."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S+00:00")


@dataclass(frozen=True)
class CapInfo:
    language: str
    category: str
    event: str
    urgency: str
    severity: str
    certainty: str
    headline: str
    description: str
    area_desc: str
    polygon: str | None = None
    circle: str | None = None
    expires: datetime | None = None
    effective: datetime | None = None
    response_type: str | None = None


@dataclass(frozen=True)
class CapMessage:
    identifier: str
    sender: str
    sender_name: str
    sent: datetime
    infos: tuple[CapInfo, ...]
    code: str = "civix-official"

    @property
    def updated(self) -> datetime:
        return self.sent


def _sub(parent: ET.Element, tag: str, text: str | None, ns: str = CAP_NS) -> ET.Element:
    element = ET.SubElement(parent, f"{{{ns}}}{tag}")
    if text is not None:
        element.text = text
    return element


def cap_element(message: CapMessage) -> ET.Element:
    alert = ET.Element(f"{{{CAP_NS}}}alert")
    _sub(alert, "identifier", message.identifier)
    _sub(alert, "sender", message.sender)
    _sub(alert, "sent", cap_time(message.sent))
    _sub(alert, "status", "Actual")
    _sub(alert, "msgType", "Alert")
    _sub(alert, "scope", "Public")
    _sub(alert, "code", message.code)
    for info in message.infos:
        node = _sub(alert, "info", None)
        _sub(node, "language", info.language)
        _sub(node, "category", info.category)
        _sub(node, "event", info.event)
        if info.response_type:
            _sub(node, "responseType", info.response_type)
        _sub(node, "urgency", info.urgency)
        _sub(node, "severity", info.severity)
        _sub(node, "certainty", info.certainty)
        if info.effective:
            _sub(node, "effective", cap_time(info.effective))
        if info.expires:
            _sub(node, "expires", cap_time(info.expires))
        _sub(node, "senderName", message.sender_name)
        _sub(node, "headline", info.headline)
        _sub(node, "description", info.description)
        area = _sub(node, "area", None)
        _sub(area, "areaDesc", info.area_desc)
        if info.polygon:
            _sub(area, "polygon", info.polygon)
        if info.circle:
            _sub(area, "circle", info.circle)
    return alert


def cap_xml(message: CapMessage) -> bytes:
    return bytes(ET.tostring(cap_element(message), encoding="utf-8", xml_declaration=True))


def atom_feed(
    messages: Iterable[CapMessage], *, feed_id: str, self_url: str, now: datetime
) -> bytes:
    """An Atom feed with one entry per CAP message, the message inline in ``content``."""
    items = list(messages)
    feed = ET.Element(f"{{{ATOM_NS}}}feed")
    _sub(feed, "id", feed_id, ATOM_NS)
    _sub(feed, "title", "Civix AI official alerts (CAP 1.2)", ATOM_NS)
    updated = max((m.updated for m in items), default=now)
    _sub(feed, "updated", cap_time(updated), ATOM_NS)
    author = _sub(feed, "author", None, ATOM_NS)
    _sub(author, "name", "Civix AI", ATOM_NS)
    link = _sub(feed, "link", None, ATOM_NS)
    link.set("rel", "self")
    link.set("href", self_url)
    for message in items:
        entry = _sub(feed, "entry", None, ATOM_NS)
        _sub(entry, "id", f"urn:civix:cap:{message.identifier}", ATOM_NS)
        headline = message.infos[0].headline if message.infos else message.identifier
        _sub(entry, "title", headline, ATOM_NS)
        _sub(entry, "updated", cap_time(message.updated), ATOM_NS)
        content = _sub(entry, "content", None, ATOM_NS)
        content.set("type", "application/cap+xml")
        content.append(cap_element(message))
    return bytes(ET.tostring(feed, encoding="utf-8", xml_declaration=True))


# ---------------------------------------------------------------------- geometry


def _ring(points: list[tuple[float, float]]) -> str | None:
    """CAP polygon "lat,lon lat,lon ..." from (lon, lat) points; closed, 4+ points."""
    if len(points) < 3:
        return None
    if points[0] != points[-1]:
        points = [*points, points[0]]
    if len(points) < 4:
        return None
    return " ".join(f"{lat:.6f},{lon:.6f}" for lon, lat in points)


def _box(coords: list[tuple[float, float]], pad_deg: float = 0.0005) -> str | None:
    if not coords:
        return None
    lons, lats = [c[0] for c in coords], [c[1] for c in coords]
    w, e, s, n = min(lons) - pad_deg, max(lons) + pad_deg, min(lats) - pad_deg, max(lats) + pad_deg
    return _ring([(w, s), (e, s), (e, n), (w, n)])


def _line_coords(geometry: dict[str, Any] | None) -> list[tuple[float, float]]:
    if not geometry:
        return []
    kind, coords = geometry.get("type"), geometry.get("coordinates") or []
    if kind == "LineString":
        return [(float(x), float(y)) for x, y, *_ in coords]
    if kind == "MultiLineString":
        return [(float(x), float(y)) for line in coords for x, y, *_ in line]
    return []


def shape_area(shape: Any) -> tuple[str | None, str | None]:
    """(polygon, circle) for a shapely geometry of an incident alert's target."""
    if shape is None or shape.is_empty:
        return None, None
    if shape.geom_type == "Point":
        return None, f"{shape.y:.6f},{shape.x:.6f} 0.5"
    if shape.geom_type == "Polygon":
        return _ring([(float(x), float(y)) for x, y, *_ in shape.exterior.coords]), None
    if shape.geom_type == "MultiPolygon":
        biggest = max(shape.geoms, key=lambda g: g.area)
        return _ring([(float(x), float(y)) for x, y, *_ in biggest.exterior.coords]), None
    minx, miny, maxx, maxy = shape.bounds
    return _box([(minx, miny), (maxx, maxy)]), None


# ---------------------------------------------------------------------- the two sources


def severity_word(score: float | None) -> str:
    if score is None or math.isnan(score):
        return "Unknown"
    if score >= 0.8:
        return "Severe"
    if score >= 0.5:
        return "Moderate"
    if score > 0:
        return "Minor"
    return "Unknown"


def from_incident_alert(
    alert: Any, incident: Any, municipality_name: str, *, sender: str, sender_name: str
) -> CapMessage:
    """A published incident alert. ``draft_text`` is the text staff approved for the public."""
    polygon, circle = shape_area(_to_shape(alert.geographic_target))
    category = getattr(incident.canonical_category, "value", str(incident.canonical_category))
    event = category.replace("_", " ").capitalize()
    info = CapInfo(
        language="en",
        category="Safety",
        event=event,
        urgency="Expected",
        severity=severity_word(alert.severity),
        certainty="Observed",
        headline=f"{event} — {municipality_name}",
        description=alert.draft_text,
        area_desc=municipality_name,
        polygon=polygon,
        circle=circle,
        expires=alert.expires_at,
        effective=alert.published_at,
        response_type="Monitor",
    )
    return CapMessage(
        identifier=f"civix-alert-{alert.id}",
        sender=sender,
        sender_name=sender_name,
        sent=alert.published_at,
        infos=(info,),
    )


def from_road_closure(update: Any, *, sender: str, sender_name: str) -> CapMessage:
    """An official road closure in effect. No note and no staff names: public fields only."""
    roads = list(update.road_names or [])
    area = ", ".join(roads) if roads else "Road closure"
    polygon = _box(_line_coords(update.geometry))
    cause = str(update.cause).replace("_", " ").lower()
    text_ne = templates.road_status("CLOSED", kind="AREA", name=area, roads=roads)
    common = {
        "category": "Transport",
        "urgency": "Immediate",
        "severity": "Moderate",
        "certainty": "Observed",
        "area_desc": area,
        "polygon": polygon,
        "expires": update.expected_end_at,
        "effective": update.starts_at,
        "response_type": "Avoid",
    }
    english = CapInfo(
        language="en",
        event="Road closure",
        headline=f"Road closed: {area}",
        description=f"Officials have closed this road ({cause}). Use another route.",
        **common,
    )
    nepali = CapInfo(
        language="ne",
        event="सडक बन्द",
        headline=text_ne.title_ne,
        description="अधिकारीहरूले यो सडक बन्द गरेका छन्। अर्को बाटो प्रयोग गर्नुहोस्।",
        **common,
    )
    return CapMessage(
        identifier=f"civix-road-{update.id}-v{update.version}",
        sender=sender,
        sender_name=sender_name,
        sent=max(update.starts_at, update.updated_at),
        infos=(english, nepali),
    )


def _to_shape(geometry: Any) -> Any:
    if geometry is None:
        return None
    from geoalchemy2.shape import to_shape

    return to_shape(geometry)
