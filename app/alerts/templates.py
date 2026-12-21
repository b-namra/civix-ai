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
    if kind == "TRIP":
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
