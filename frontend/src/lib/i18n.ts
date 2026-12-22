"use client";

import { useSyncExternalStore } from "react";

/** The two languages of the citizen screens. Staff screens stay in English. */
export type Lang = "en" | "ne";
const KEY = "civix.lang";
const listeners = new Set<() => void>();

function read(): Lang {
  try { return localStorage.getItem(KEY) === "ne" ? "ne" : "en"; } catch { return "en"; }
}
export function setLang(lang: Lang) {
  try { localStorage.setItem(KEY, lang); } catch { /* private mode: the choice lasts until reload */ }
  listeners.forEach((l) => l());
}
const subscribe = (l: () => void) => { listeners.add(l); window.addEventListener("storage", l); return () => { listeners.delete(l); window.removeEventListener("storage", l); }; };

export function useLang(): Lang {
  return useSyncExternalStore(subscribe, read, () => "en");
}

const WORDS = {
  whereTo: { en: "Where to?", ne: "कहाँ जाने?" },
  searchPlace: { en: "Search a place in Kathmandu", ne: "काठमाडौंको ठाउँ खोज्नुहोस्" },
  map: { en: "Map", ne: "नक्सा" },
  alerts: { en: "Alerts", ne: "सूचना" },
  report: { en: "Report", ne: "रिपोर्ट" },
  reportAProblem: { en: "Report a problem", ne: "समस्या रिपोर्ट गर्नुहोस्" },
  layers: { en: "Road status", ne: "सडकको अवस्था" },
  legendTitle: { en: "Road status", ne: "सडकको अवस्था" },
  closed: { en: "Closed", ne: "बन्द" },
  likelyBlocked: { en: "Likely blocked", ne: "अवरुद्ध हुन सक्ने" },
  caution: { en: "Caution", ne: "सावधानी" },
  flood: { en: "Flood-prone", ne: "बाढी जोखिम" },
  tapRoad: { en: "Tap a coloured road for details.", ne: "विवरणका लागि रङ्गीन सडकमा थिच्नुहोस्।" },
  noneShown: { en: "No closures or restrictions right now.", ne: "अहिले कुनै बन्द वा प्रतिबन्ध छैन।" },
  confidence: { en: "Confidence", ne: "विश्वसनीयता" },
  why: { en: "Why", ne: "किन" },
  until: { en: "Expected to end", ne: "अन्त्य हुने अनुमान" },
  close: { en: "Close", ne: "बन्द गर्नुहोस्" },
  // report
  reportTitle: { en: "Report a problem", ne: "समस्या रिपोर्ट गर्नुहोस्" },
  whatHappened: { en: "What is the problem?", ne: "समस्या के हो?" },
  photo: { en: "Photo", ne: "फोटो" },
  addPhoto: { en: "Take or choose a photo", ne: "फोटो खिच्नुहोस् वा छान्नुहोस्" },
  changePhoto: { en: "Change photo", ne: "फोटो बदल्नुहोस्" },
  location: { en: "Where is it?", ne: "कहाँ छ?" },
  useMyLocation: { en: "Use my location", ne: "मेरो स्थान प्रयोग गर्नुहोस्" },
  pickOnMap: { en: "Pick on map", ne: "नक्सामा छान्नुहोस्" },
  detailsOptional: { en: "Details (optional)", ne: "विवरण (वैकल्पिक)" },
  send: { en: "Send report", ne: "रिपोर्ट पठाउनुहोस्" },
  sending: { en: "Sending…", ne: "पठाउँदै…" },
  thanks: { en: "Report sent. Thank you.", ne: "रिपोर्ट पठाइयो। धन्यवाद।" },
  signInToReport: { en: "Sign in to send a report", ne: "रिपोर्ट पठाउन साइन इन गर्नुहोस्" },
  setPin: { en: "Use this spot", ne: "यो ठाउँ प्रयोग गर्नुहोस्" },
  movePin: { en: "Move the map to put the pin on the problem.", ne: "समस्या भएको ठाउँमा पिन राख्न नक्सा सार्नुहोस्।" },
  // alerts
  yourAlerts: { en: "Your alerts", ne: "तपाईंका सूचना" },
  signOut: { en: "Sign out", ne: "साइन आउट" },
  markAllRead: { en: "Mark all read", ne: "सबै पढिसकेको चिन्ह लगाउनुहोस्" },
  followArea: { en: "Follow an area", ne: "क्षेत्र पछ्याउनुहोस्" },
  areasYouFollow: { en: "Areas you follow", ne: "तपाईंले पछ्याएका क्षेत्र" },
  noAlerts: { en: "No alerts yet. You get one when a road in an area you follow changes, or heavy rain is recorded there.", ne: "अहिलेसम्म कुनै सूचना छैन। तपाईंले पछ्याएको क्षेत्रमा सडक परिवर्तन भए वा भारी वर्षा भए सूचना आउँछ।" },
  noAreas: { en: "You are not following any area yet.", ne: "तपाईंले अहिलेसम्म कुनै क्षेत्र पछ्याउनुभएको छैन।" },
  live: { en: "Live", ne: "प्रत्यक्ष" },
  reconnecting: { en: "Reconnecting…", ne: "पुनः जडान हुँदै…" },
  followHelp: { en: "You get an alert when a road in the area is closed by an official or reported blocked by several people, or when heavy rain is recorded there. You can follow up to 20 areas.", ne: "तपाईंले पछ्याएको क्षेत्रमा सडक आधिकारिक रूपमा बन्द भए, धेरै मानिसले अवरुद्ध भएको जनाए वा भारी वर्षा भए सूचना आउँछ। तपाईं २० वटासम्म क्षेत्र पछ्याउन सक्नुहुन्छ।" },
  radius: { en: "Radius", ne: "दायरा" },
  signedInAs: { en: "Signed in as", ne: "साइन इन गरिएको:" },
  searchForPlace: { en: "Search for a place", ne: "ठाउँ खोज्नुहोस्" },
  allQuiet: { en: "All quiet", ne: "सबै शान्त छ" },
  newBadge: { en: "New", ne: "नयाँ" },
} as const;
export type WordKey = keyof typeof WORDS;

export const tr = (lang: Lang, key: WordKey): string => WORDS[key][lang];
export function useT() { const lang = useLang(); return { lang, t: (key: WordKey) => tr(lang, key) }; }
