"""The content the apps show until an administrator edits it.

Written by the project team to match what the backend does today. The Nepali text
is a first translation and should be checked by a native speaker before release.
"""

from __future__ import annotations

from typing import Any


def _page(
    title_en: str, title_ne: str, sections: list[tuple[str, str, str, str, str]]
) -> dict[str, Any]:
    return {
        "en": {
            "title": title_en,
            "sections": [{"id": s[0], "heading": s[1], "body": s[2]} for s in sections],
        },
        "ne": {
            "title": title_ne,
            "sections": [{"id": s[0], "heading": s[3], "body": s[4]} for s in sections],
        },
    }


HELP = _page(
    "Help",
    "सहायता",
    [
        (
            "report",
            "Reporting a problem",
            "Take a photo, pick a category, check the location and send. The municipality "
            "checks every report. You can follow yours under My reports, where each step "
            "and any note from the office is shown.",
            "समस्या रिपोर्ट गर्ने",
            "फोटो खिच्नुहोस्, विधा छान्नुहोस्, स्थान जाँच्नुहोस् र पठाउनुहोस्। नगरपालिकाले हरेक "
            "रिपोर्ट जाँच्छ। 'मेरा रिपोर्टहरू' मा तपाईं आफ्नो रिपोर्टको हरेक चरण र कार्यालयको "
            "टिप्पणी हेर्न सक्नुहुन्छ।",
        ),
        (
            "me_too",
            "Already reported? Press Me too",
            "Before you send, the app shows problems already reported nearby. If yours is one "
            "of them, press Me too. It counts as your report and shows the office how many "
            "people are affected. Each person counts once.",
            "पहिले नै रिपोर्ट भएको छ? 'मलाई पनि' थिच्नुहोस्",
            "पठाउनुअघि एपले नजिकै पहिले रिपोर्ट भएका समस्याहरू देखाउँछ। तपाईंको समस्या तीमध्ये "
            "एक हो भने 'मलाई पनि' थिच्नुहोस्। यो तपाईंको रिपोर्टका रूपमा गनिन्छ र कति जना "
            "प्रभावित छन् भनेर कार्यालयलाई देखाउँछ। हरेक व्यक्ति एक पटक मात्र गनिन्छ।",
        ),
        (
            "road_status",
            "What the road colours mean",
            "Closed: the authorities closed the road. Likely blocked: at least two different "
            "signed-in people reported it blocked in the last few hours; it is not confirmed "
            "by officials, and routes only slow it down. Caution: something was reported. "
            "Open: recent reports say it is passable. Reports fade after a few hours, and "
            "staff can mark a road clear after checking it.",
            "सडकका रङको अर्थ",
            "बन्द: अधिकारीहरूले सडक बन्द गरेका छन्। सम्भवतः अवरुद्ध: पछिल्ला केही घण्टामा कम्तीमा "
            "दुई फरक साइन इन गरेका व्यक्तिले अवरुद्ध भनेर रिपोर्ट गरेका छन्; यो अधिकारीहरूले "
            "पुष्टि गरेको होइन। सावधानी: केही रिपोर्ट गरिएको छ। खुला: हालका रिपोर्टहरूले बाटो "
            "चल्छ भन्छन्। रिपोर्टहरू केही घण्टापछि हराउँछन्, र कर्मचारीले जाँचेपछि सडक खुला भनी "
            "चिन्ह लगाउन सक्छन्।",
        ),
        (
            "alerts",
            "Alerts and quiet hours",
            "Save an area or a trip to get alerts when a road there closes or is reported "
            "blocked, when heavy rain falls there, and when the municipality sends an official "
            "alert. In Notification settings you can turn each kind on or off and set quiet "
            "hours: alerts still appear in the app, but your phone stays silent. Official "
            "alerts come through quiet hours unless you choose otherwise.",
            "सूचना र शान्त समय",
            "कुनै क्षेत्र वा यात्रा सुरक्षित गर्नुहोस्, अनि त्यहाँको सडक बन्द हुँदा वा अवरुद्ध भनी "
            "रिपोर्ट हुँदा, त्यहाँ भारी वर्षा हुँदा र नगरपालिकाले आधिकारिक सूचना पठाउँदा "
            "तपाईंले सूचना पाउनुहुन्छ। 'सूचना सेटिङ' मा हरेक प्रकार खोल्न वा बन्द गर्न र शान्त "
            "समय राख्न सकिन्छ: सूचना एपमा देखिन्छ तर फोन बज्दैन। तपाईंले अन्यथा नछानेसम्म "
            "आधिकारिक सूचना शान्त समयमा पनि आउँछ।",
        ),
        (
            "sending_twice",
            "If sending fails",
            "If your connection drops while sending, try again. The app gives each report an "
            "id, so sending the same report twice never creates two.",
            "पठाउन नसकिए",
            "पठाउँदा जडान टुट्यो भने फेरि प्रयास गर्नुहोस्। एपले हरेक रिपोर्टलाई एउटा पहिचान "
            "दिन्छ, त्यसैले एउटै रिपोर्ट दुई पटक पठाउँदा दुईवटा बन्दैन।",
        ),
        (
            "guest",
            "Using the app without an account",
            "Without signing in you can see the map, road statuses, routes and public alerts. "
            "Reporting, Me too, alerts for your places and My reports need an account.",
            "खाता बिना एप प्रयोग",
            "साइन इन नगरी पनि नक्सा, सडकको अवस्था, बाटो र सार्वजनिक सूचना हेर्न सकिन्छ। रिपोर्ट "
            "गर्न, 'मलाई पनि' थिच्न, आफ्ना ठाउँका सूचना पाउन र 'मेरा रिपोर्टहरू' हेर्न खाता चाहिन्छ।",
        ),
        (
            "delete_account",
            "Deleting your account",
            "In Account you can download a copy of your data or delete your account. Deleting "
            "removes your saved places, alerts, settings and sign-in. Your reports stay so the "
            "municipality can finish the work, but without your name, description or any link "
            "to you. Photos are deleted unless an open problem still needs them as evidence; "
            "then they stay without any link to you.",
            "खाता मेटाउने",
            "'खाता' मा तपाईं आफ्नो डाटाको प्रति डाउनलोड गर्न वा खाता मेटाउन सक्नुहुन्छ। मेटाउँदा "
            "सुरक्षित ठाउँ, सूचना, सेटिङ र साइन इन हट्छन्। नगरपालिकाले काम सक्न सकोस् भनेर "
            "रिपोर्टहरू रहन्छन्, तर तपाईंको नाम, विवरण वा तपाईंसँगको कुनै सम्बन्ध बिना। खुला "
            "समस्याले प्रमाणका रूपमा नचाहिएसम्म फोटो मेटिन्छन्; चाहिएमा तपाईंसँगको सम्बन्ध बिना रहन्छन्।",
        ),
    ],
)

ABOUT = _page(
    "About Civix AI",
    "सिभिक्स एआईको बारेमा",
    [
        (
            "what",
            "What this app is",
            "Civix AI lets people report civic problems such as road damage, garbage, illegal "
            "dumping, waterlogging and obstructions, and see road conditions across the "
            "Kathmandu Valley. Municipal staff review the reports, fix the problems and tell "
            "reporters what happened.",
            "यो एप के हो",
            "सिभिक्स एआईबाट मानिसहरूले सडक क्षति, फोहोर, अवैध फोहोर फाल्ने, पानी जम्ने र अवरोध "
            "जस्ता नागरिक समस्या रिपोर्ट गर्न र काठमाडौं उपत्यकाभरिको सडकको अवस्था हेर्न सक्छन्। "
            "नगरपालिकाका कर्मचारीले रिपोर्ट जाँच्छन्, समस्या समाधान गर्छन् र रिपोर्ट गर्नेलाई के "
            "भयो भनेर जानकारी दिन्छन्।",
        ),
        (
            "ai",
            "How AI is used",
            "A photo model suggests a category and how serious the damage looks. It can be "
            "wrong, and it never closes a road or decides anything on its own: staff make every "
            "decision. Road statuses come from rules that weigh official updates and signed-in "
            "citizens' reports.",
            "एआई कसरी प्रयोग हुन्छ",
            "फोटो मोडेलले विधा र क्षति कति गम्भीर देखिन्छ भनेर सुझाव दिन्छ। यो गलत हुन सक्छ, र "
            "यसले आफैं सडक बन्द गर्दैन वा कुनै निर्णय गर्दैन: सबै निर्णय कर्मचारीले गर्छन्। सडकको "
            "अवस्था आधिकारिक अपडेट र साइन इन गरेका नागरिकका रिपोर्टलाई तौलने नियमबाट आउँछ।",
        ),
        (
            "limits",
            "What it is not",
            "This app is not an emergency service. In an emergency, call 100 (police), "
            "101 (fire) or 102 (ambulance). A road shown as likely blocked from citizens' "
            "reports is not an official closure.",
            "यो के होइन",
            "यो एप आपतकालीन सेवा होइन। आपतकालमा १०० (प्रहरी), १०१ (दमकल) वा १०२ (एम्बुलेन्स) मा "
            "फोन गर्नुहोस्। नागरिकका रिपोर्टबाट सम्भवतः अवरुद्ध देखिएको सडक आधिकारिक रूपमा बन्द "
            "गरिएको होइन।",
        ),
        (
            "credits",
            "Data and credits",
            "Map data © OpenStreetMap contributors (ODbL). Weather forecasts by Open-Meteo.com "
            "(CC BY 4.0).",
            "डाटा र श्रेय",
            "नक्साको डाटा © OpenStreetMap योगदानकर्ताहरू (ODbL)। मौसम पूर्वानुमान Open-Meteo.com "
            "(CC BY 4.0) बाट।",
        ),
    ],
)

DEFAULTS: dict[str, dict[str, Any]] = {"help": HELP, "about": ABOUT}
