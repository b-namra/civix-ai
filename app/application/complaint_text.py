# ruff: noqa: E501  (letter paragraphs are one line each, as a person would paste them)
"""Complaint letters for offices that do not use Civix, in English and Nepali.

The text holds facts about the problem only. It never carries who reported it,
free-text descriptions or photos, because the letter leaves the system. Dates
are written in the Gregorian calendar (AD); converting to Bikram Sambat is left
to whoever sends the letter.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.application.offices import Office
from app.domain.enums import IncidentCategory, IncidentStatus

CATEGORY_EN: dict[IncidentCategory, str] = {
    IncidentCategory.POTHOLE: "pothole",
    IncidentCategory.ROAD_DAMAGE: "damaged road surface",
    IncidentCategory.SINKHOLE: "sinkhole",
    IncidentCategory.GARBAGE: "uncollected garbage",
    IncidentCategory.ILLEGAL_DUMPING: "illegally dumped waste",
    IncidentCategory.WATERLOGGING: "waterlogging",
    IncidentCategory.ROAD_OBSTRUCTION: "road obstruction",
    IncidentCategory.FALLEN_TREE: "fallen tree",
    IncidentCategory.LANDSLIDE: "landslide",
    IncidentCategory.FLOOD: "flooding",
    IncidentCategory.CONSTRUCTION_DISRUPTION: "disruption caused by construction work",
    IncidentCategory.INFRASTRUCTURE_DAMAGE: "damaged public infrastructure",
    IncidentCategory.UTILITY_DISRUPTION: "disruption of a public utility service",
    IncidentCategory.OTHER: "public problem",
}

CATEGORY_NE: dict[IncidentCategory, str] = {
    IncidentCategory.POTHOLE: "सडकमा खाल्डो",
    IncidentCategory.ROAD_DAMAGE: "सडक सतह बिग्रिएको",
    IncidentCategory.SINKHOLE: "जमिन भासिएको",
    IncidentCategory.GARBAGE: "फोहोर नउठेको",
    IncidentCategory.ILLEGAL_DUMPING: "अवैध रूपमा फोहोर फालिएको",
    IncidentCategory.WATERLOGGING: "पानी जमेको (जलमग्न)",
    IncidentCategory.ROAD_OBSTRUCTION: "सडकमा अवरोध",
    IncidentCategory.FALLEN_TREE: "रुख ढलेको",
    IncidentCategory.LANDSLIDE: "पहिरो",
    IncidentCategory.FLOOD: "बाढी",
    IncidentCategory.CONSTRUCTION_DISRUPTION: "निर्माण कार्यका कारण अवरोध",
    IncidentCategory.INFRASTRUCTURE_DAMAGE: "सार्वजनिक पूर्वाधारमा क्षति",
    IncidentCategory.UTILITY_DISRUPTION: "सार्वजनिक सेवामा अवरोध",
    IncidentCategory.OTHER: "सार्वजनिक समस्या",
}

_STATUS_EN: dict[IncidentStatus, str] = {
    IncidentStatus.DETECTED: "reported, not yet checked",
    IncidentStatus.UNVERIFIED: "reported, not yet checked",
    IncidentStatus.VERIFIED: "checked by the municipality",
    IncidentStatus.ACKNOWLEDGED: "acknowledged by the municipality",
    IncidentStatus.ASSIGNED: "assigned to a team",
    IncidentStatus.IN_PROGRESS: "work in progress",
    IncidentStatus.REOPENED: "reopened, the problem is still there",
    IncidentStatus.RESOLVED: "marked as fixed; awaiting the reporter's confirmation",
    IncidentStatus.DISMISSED: "closed",
}
_STATUS_NE: dict[IncidentStatus, str] = {
    IncidentStatus.DETECTED: "रिपोर्ट भएको, जाँच हुन बाँकी",
    IncidentStatus.UNVERIFIED: "रिपोर्ट भएको, जाँच हुन बाँकी",
    IncidentStatus.VERIFIED: "नगरपालिकाले जाँच गरेको",
    IncidentStatus.ACKNOWLEDGED: "नगरपालिकाले जानकारी स्वीकार गरेको",
    IncidentStatus.ASSIGNED: "जिम्मेवारी तोकिएको",
    IncidentStatus.IN_PROGRESS: "काम भइरहेको",
    IncidentStatus.REOPENED: "पुनः खोलिएको, समस्या अझै कायम",
    IncidentStatus.RESOLVED: "समाधान भएको भनिएको; रिपोर्टरको पुष्टि बाँकी",
    IncidentStatus.DISMISSED: "बन्द गरिएको",
}


@dataclass(frozen=True)
class ComplaintFacts:
    reference: str
    category: IncidentCategory
    status: IncidentStatus
    latitude: float
    longitude: float
    first_reported: datetime | None
    report_count: int
    office: Office
    ward_code: str | None = None
    ward_name: str | None = None
    municipality_name: str | None = None


def _map_link(facts: ComplaintFacts) -> str:
    lat, lon = f"{facts.latitude:.6f}", f"{facts.longitude:.6f}"
    return f"https://www.openstreetmap.org/?mlat={lat}&mlon={lon}#map=18/{lat}/{lon}"


def _date(value: datetime | None) -> str:
    return value.date().isoformat() if value else "-"


def _place_en(facts: ComplaintFacts) -> str:
    parts = []
    if facts.ward_code:
        parts.append(
            f"Ward {facts.ward_code}" + (f" ({facts.ward_name})" if facts.ward_name else "")
        )
    if facts.municipality_name:
        parts.append(facts.municipality_name)
    return ", ".join(parts) or "location below"


def _place_ne(facts: ComplaintFacts) -> str:
    parts = []
    if facts.ward_code:
        parts.append(
            f"वडा नं. {facts.ward_code}" + (f" ({facts.ward_name})" if facts.ward_name else "")
        )
    if facts.municipality_name:
        parts.append(facts.municipality_name)
    return ", ".join(parts) or "तलको स्थान"


def english(facts: ComplaintFacts) -> str:
    kind = CATEGORY_EN[facts.category]
    reports = (
        "1 citizen report" if facts.report_count == 1 else f"{facts.report_count} citizen reports"
    )
    return f"""To: The Chief, {facts.office.name_en}

Subject: {kind.capitalize()} reported at {_place_en(facts)}

Dear Sir/Madam,

Through the Civix AI civic reporting system we have received {reports} of the following problem, which may fall under the responsibility of your office:

  Problem:         {kind}
  Place:           {_place_en(facts)}
  Coordinates:     {facts.latitude:.6f}, {facts.longitude:.6f}
  Map:             {_map_link(facts)}
  First reported:  {_date(facts.first_reported)} (AD)
  Current status:  {_STATUS_EN[facts.status]}
  Reference:       {facts.reference}

We kindly request you to inspect the place, arrange the necessary repair or clearing, and let us know the outcome. If this problem is not the responsibility of your office, please tell us which office it belongs to.

Thank you.

[Name and contact of the sender]

(Draft prepared with Civix AI from citizen reports. It contains no personal details of the reporters.)
"""


def nepali(facts: ComplaintFacts) -> str:
    kind = CATEGORY_NE[facts.category]
    return f"""श्रीमान् प्रमुख ज्यू,
{facts.office.name_ne}

विषय: {_place_ne(facts)}मा "{kind}" सम्बन्धमा ध्यानाकर्षण।

महोदय,

सिविक्स एआई (Civix AI) नागरिक रिपोर्टिङ प्रणालीमार्फत {facts.report_count} वटा नागरिक रिपोर्ट प्राप्त भएको छ । तपाईंको कार्यालयको जिम्मेवारीभित्र पर्न सक्ने देहायको समस्याको विवरण यस प्रकार छ:

  समस्या:            {kind}
  स्थान:             {_place_ne(facts)}
  अक्षांश, देशान्तर:  {facts.latitude:.6f}, {facts.longitude:.6f}
  नक्सा:             {_map_link(facts)}
  पहिलो रिपोर्ट मिति: {_date(facts.first_reported)} (ई.सं.)
  हालको अवस्था:      {_STATUS_NE[facts.status]}
  सन्दर्भ नम्बर:      {facts.reference}

कृपया उक्त स्थानको निरीक्षण गरी आवश्यक मर्मत वा सफाइको व्यवस्था मिलाइदिनुहुन र सोको जानकारी गराइदिनुहुन अनुरोध छ । यदि यो समस्या तपाईंको कार्यालयको जिम्मेवारीभित्र पर्दैन भने कृपया कुन निकायको जिम्मेवारी हो भन्ने जानकारी गराइदिनुहुन अनुरोध छ ।

धन्यवाद ।

[पठाउनेको नाम र सम्पर्क]

(यो मस्यौदा नागरिक रिपोर्टका आधारमा Civix AI ले तयार पारेको हो । यसमा रिपोर्ट गर्ने व्यक्तिको कुनै व्यक्तिगत विवरण छैन ।)
"""
