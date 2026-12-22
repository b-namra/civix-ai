"""Alert text in English and Nepali, from fixed templates. No machine translation.

Every alert is built here from a template and a few values (a place name, a number
of millimetres). Nepali numbers are written in Devanagari digits. Names (a road, a
saved area) are shown as they were entered.

The Nepali wording was written for this project and should be checked by a native
speaker before release; change it here and nowhere else.
"""

from __future__ import annotations

from dataclasses import dataclass

_DEVANAGARI_DIGITS = str.maketrans("0123456789", "०१२३४५६७८९")


def nepali_digits(value: object) -> str:
    return str(value).translate(_DEVANAGARI_DIGITS)


@dataclass(frozen=True)
class AlertText:
    title_en: str
    title_ne: str
    body_en: str
    body_ne: str


def _scope(kind: str, name: str) -> tuple[str, str]:
    """Where it is: 'on your trip "X"' or 'in your area "X"', in both languages."""
    if kind in ("TRIP", "PLANNED"):
        return f"on your trip “{name}”", f"तपाईंको यात्रा “{name}” मा"
    return f"in your area “{name}”", f"तपाईंको क्षेत्र “{name}” मा"


def road_status(status: str, *, kind: str, name: str, roads: list[str]) -> AlertText:
    """A road a subscription covers became CLOSED (official) or LIKELY_BLOCKED (citizens)."""
    scope_en, scope_ne = _scope(kind, name)
    place = ", ".join(roads[:3]) if roads else name
    if status == "CLOSED":
        return AlertText(
            title_en=f"Road closed: {place}",
            title_ne=f"सडक बन्द: {place}",
            body_en=f"Officials have closed a road {scope_en}.",
            body_ne=f"{scope_ne} अधिकारीहरूले एउटा सडक बन्द गरेका छन्।",
        )
    if status == "LIKELY_BLOCKED":
        return AlertText(
            title_en=f"Road likely blocked: {place}",
            title_ne=f"सडक अवरुद्ध हुन सक्छ: {place}",
            body_en=(
                f"Several people report that a road {scope_en} is blocked. "
                "This comes from citizen reports, not an official closure."
            ),
            body_ne=(
                f"{scope_ne} एउटा सडक अवरुद्ध भएको धेरै नागरिकले जानकारी दिएका छन्। "
                "यो नागरिकको रिपोर्ट हो, आधिकारिक बन्द होइन।"
            ),
        )
    raise ValueError(f"No alert template for road status {status}")


def rain(*, kind: str, name: str, mm: float, hours: int, threshold_mm: float) -> AlertText:
    """Rain over a subscription passed a reporting-rate threshold from ``rules.Params``."""
    scope_en, scope_ne = _scope(kind, name)
    amount, limit = f"{mm:.0f}", f"{threshold_mm:.0f}"
    return AlertText(
        title_en=f"Heavy rain: {name}",
        title_ne=f"भारी वर्षा: {name}",
        body_en=(
            f"{amount} mm of rain fell {scope_en} in the last {hours} hours. "
            f"Flood reports usually rise past {limit} mm. This is a reporting-rate "
            "heuristic, not a flood forecast."
        ),
        body_ne=(
            f"पछिल्लो {nepali_digits(hours)} घण्टामा {scope_ne} {nepali_digits(amount)} मिमि "
            f"वर्षा भयो। सामान्यतया {nepali_digits(limit)} मिमिभन्दा बढी वर्षा हुँदा बाढीका "
            "रिपोर्ट बढ्छन्। यो रिपोर्ट दरमा आधारित अनुमान हो, बाढीको पूर्वानुमान होइन।"
        ),
    )


def planned_trip(
    status: str,
    *,
    name: str,
    roads: list[str],
    departs_local: str,
    delay_minutes: int | None,
    no_route: bool,
) -> AlertText:
    """A road on a planned trip is blocked around its usual departure time.

    ``delay_minutes`` is how much longer the route planned around it takes now (None
    when it couldn't be worked out); ``no_route`` means no way through was found.
    """
    base = road_status(status, kind="PLANNED", name=name, roads=roads)
    time_ne = nepali_digits(departs_local)
    if no_route:
        extra_en = "No other route was found right now."
        extra_ne = "अहिले अर्को बाटो भेटिएन।"
    elif delay_minutes is None:
        extra_en, extra_ne = "", ""
    elif delay_minutes <= 0:
        extra_en = "A route around it takes no longer than usual."
        extra_ne = "यसलाई छलेर जाने बाटोमा सामान्यभन्दा बढी समय लाग्दैन।"
    else:
        extra_en = f"A route around it takes about {delay_minutes} min longer than usual."
        extra_ne = (
            f"यसलाई छलेर जाने बाटोमा सामान्यभन्दा करिब {nepali_digits(delay_minutes)} मिनेट बढी लाग्छ।"
        )
    return AlertText(
        title_en=base.title_en,
        title_ne=base.title_ne,
        body_en=" ".join(
            part
            for part in (base.body_en, f"Your usual departure is {departs_local}.", extra_en)
            if part
        ),
        body_ne=" ".join(
            part
            for part in (base.body_ne, f"तपाईं सामान्यतया {time_ne} मा निस्कनुहुन्छ।", extra_ne)
            if part
        ),
    )
