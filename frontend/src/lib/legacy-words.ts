import type { Lang } from "./i18n";

/** Nepali for the older staff data screens (observations, traffic and the other data pages). A native speaker should review it. */
const NE: Record<string, string> = {
  "Evidence layer": "प्रमाण तह", Observations: "अवलोकनहरू", "Raw and normalized signals retained with source provenance": "स्रोतसहित राखिएका कच्चा र मिलाइएका संकेतहरू",
  Time: "समय", Indicator: "सूचक", Source: "स्रोत", Location: "स्थान", Confidence: "विश्वास", State: "अवस्था",
  "Observation position": "अवलोकनको स्थान", "Normalized indicator": "मिलाइएको सूचक", "Linked incident": "जोडिएको घटना",
  Provider: "प्रदायक", Upstream: "मूल स्रोत", Observed: "अवलोकन गरिएको", Freshness: "ताजापन", "Why am I seeing this?": "म यो किन देखिरहेको छु?",
  "GIS assets": "GIS सम्पत्ति", "Critical infrastructure": "महत्त्वपूर्ण पूर्वाधार", "Persisted facilities, road access and nearby operational context": "सुविधा, सडक पहुँच र नजिकको अवस्था",
  "Selected facility": "छानिएको सुविधा",
  "Current operational picture": "हालको अवस्था", "Data contract": "डेटा सम्झौता", "Demo summary · not a verified backend fact": "नमुना सारांश · प्रमाणित तथ्य होइन",
  Fallback: "विकल्प", Flow: "प्रवाह", "Intelligence summary": "सारांश", "Normalized index": "मिलाइएको सूचकाङ्क", "Operational notes": "सञ्चालन टिप्पणी",
  "Persisted snapshots": "सुरक्षित तस्बिरहरू", Polling: "नियमित जाँच", "Six-hour signal trend": "छ घण्टाको संकेत प्रवृत्ति", "Typed demo adapter": "नमुना डेटा",
  "Weather intelligence": "मौसम जानकारी", Environment: "वातावरण", "Persisted normalized observations and forecast guidance": "सुरक्षित अवलोकन र पूर्वानुमान",
  "Hydrology intelligence": "जलविज्ञान जानकारी", "Water systems": "पानी प्रणाली", "Station readings, river trends and threshold context": "स्टेसन रिडिङ, नदीको प्रवृत्ति र सीमा",
  "Hazard intelligence": "जोखिम जानकारी", "Risk layer": "जोखिम तह", "Active hazard observations and derived exposure indicators": "सक्रिय जोखिम र प्रभाव सूचक",
  "Traffic intelligence": "ट्राफिक जानकारी", Mobility: "आवागमन", "Normalized road speeds, disruption and access context": "सडकको गति, अवरोध र पहुँच",
  "Operational analytics": "सञ्चालन विश्लेषण", Analysis: "विश्लेषण", "Cross-domain trends and response performance": "प्रवृत्ति र प्रतिक्रियाको काम",
  "Data sources": "डेटा स्रोत", Provenance: "स्रोत", "Provider availability, ingestion state and normalized snapshots": "प्रदायक, डेटा आगमन र तस्बिर",
  "System health": "प्रणालीको अवस्था", Platform: "प्लेटफर्म", "Core service and persistence health monitoring": "मुख्य सेवा र भण्डारणको अनुगमन",
  "Workspace settings": "कार्यस्थल सेटिङ", Configuration: "मिलान", "Operational display, data mode and alert preferences": "प्रदर्शन, डेटा मोड र सूचना रोजाइ",
  observed: "अवलोकन", derived: "निकालिएको", prediction: "अनुमान", "ai-summary": "AI सारांश",
  critical: "अति गम्भीर", high: "उच्च", moderate: "मध्यम", low: "न्यून", informational: "जानकारी", live: "प्रत्यक्ष", fresh: "ताजा", stale: "पुरानो", unavailable: "उपलब्ध छैन",
};

/** The Nepali for a fixed English phrase on the older screens, or the English if there is none. */
export const lt = (lang: Lang, english: string): string => (lang === "ne" ? NE[english] ?? english : english);
