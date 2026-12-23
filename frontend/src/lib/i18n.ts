"use client";

import { useSyncExternalStore } from "react";
import { STAFF_WORDS } from "./i18n-staff";
import { ROUND_WORDS } from "./i18n-round";
import { ADMIN_WORDS } from "./i18n-admin";
import { OFFICIAL_WORDS } from "./i18n-staff2";
import { ROADCONTROL_WORDS } from "./i18n-roadcontrol";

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
  // overview
  overview: { en: "City overview", ne: "सहरको अवस्था" },
  kathmanduNow: { en: "Kathmandu now", ne: "काठमाडौं अहिले" },
  roadsClosed: { en: "Roads closed", ne: "बन्द सडक" },
  roadsLikely: { en: "Likely blocked", ne: "अवरुद्ध हुन सक्ने" },
  roadsCaution: { en: "Caution", ne: "सावधानी" },
  activeAlerts: { en: "Active alerts", ne: "सक्रिय सूचना" },
  rainStatus: { en: "Rain", ne: "वर्षा" },
  rainNoWarnings: { en: "No heavy rain forecast in the next 24 hours.", ne: "आगामी २४ घण्टामा भारी वर्षाको पूर्वानुमान छैन।" },
  rainWarnings: { en: "Heavy rain forecast in {n} places in the next 24 hours.", ne: "आगामी २४ घण्टामा {n} ठाउँमा भारी वर्षाको पूर्वानुमान छ।" },
  rainForecastDown: { en: "The rain forecast is unavailable right now.", ne: "वर्षाको पूर्वानुमान अहिले उपलब्ध छैन।" },
  liveRain: { en: "Live rain readings", ne: "प्रत्यक्ष वर्षा मापन" },
  forecastRain: { en: "Rain forecast", ne: "वर्षा पूर्वानुमान" },
  available: { en: "available", ne: "उपलब्ध" },
  notAvailable: { en: "not available", ne: "उपलब्ध छैन" },
  updated: { en: "Updated", ne: "अद्यावधिक" },
  planRoute: { en: "Plan a route", ne: "यात्रा योजना बनाउनुहोस्" },
  upcoming: { en: "Upcoming", ne: "आउँदै गरेका" },
  upcomingEmpty: { en: "No closures are scheduled in the next 3 days and no heavy rain is forecast.", ne: "आगामी ३ दिनमा कुनै बन्द तोकिएको छैन र भारी वर्षाको पूर्वानुमान छैन।" },
  scheduledClosure: { en: "Scheduled closure", ne: "तोकिएको बन्द" },
  rainWarning: { en: "Heavy rain forecast", ne: "भारी वर्षाको पूर्वानुमान" },
  showOnMap: { en: "Show on map", ne: "नक्सामा हेर्नुहोस्" },
  areas: { en: "Areas", ne: "क्षेत्रहरू" },
  areasEmpty: { en: "No area has anything to report.", ne: "कुनै क्षेत्रमा जानकारी छैन।" },
  openIncidents: { en: "open reports", ne: "खुला रिपोर्ट" },
  openIncidentOne: { en: "open report", ne: "खुला रिपोर्ट" },
  roadsNotOkOne: { en: "road affected", ne: "प्रभावित सडक" },
  warningOne: { en: "warning", ne: "चेतावनी" },
  themeWord: { en: "Theme", ne: "रङ" },
  activeAlertOne: { en: "Active alert", ne: "सक्रिय सूचना" },
  roadsNotOk: { en: "roads affected", ne: "प्रभावित सडक" },
  warningsWord: { en: "warnings", ne: "चेतावनी" },
  basedOn: { en: "Based on citizen and official reports", ne: "नागरिक र आधिकारिक रिपोर्टमा आधारित" },
  heatmapLayer: { en: "Reports heatmap", ne: "रिपोर्टको घनत्व" },
  roadsLayer: { en: "Roads", ne: "सडक" },
  allCategories: { en: "All", ne: "सबै" },
  last24h: { en: "24 h", ne: "२४ घण्टा" },
  last7d: { en: "7 days", ne: "७ दिन" },
  last30d: { en: "30 days", ne: "३० दिन" },
  fewReports: { en: "Few reports", ne: "थोरै रिपोर्ट" },
  manyReports: { en: "Many reports", ne: "धेरै रिपोर्ट" },
  restricted: { en: "Caution or restricted", ne: "सावधानी वा प्रतिबन्ध" },
  floodWhileRain: { en: "Flood-prone (shown while raining)", ne: "बाढी जोखिम (वर्षा हुँदा)" },
  scheduledLine: { en: "Scheduled closure", ne: "तोकिएको बन्द" },
  overviewLoading: { en: "Loading the city overview. The first load can take a few seconds.", ne: "सहरको अवस्था लोड हुँदैछ। पहिलो पटक केही सेकेन्ड लाग्न सक्छ।" },
  overviewUnavailable: { en: "The city overview is unavailable right now", ne: "सहरको अवस्था अहिले उपलब्ध छैन" },
  roadsLoadingLine: { en: "Road status is loading. The numbers below will fill in by themselves.", ne: "सडकको अवस्था लोड हुँदैछ। तलका संख्या आफैं भरिनेछन्।" },
  overviewSlowHelp: { en: "The city overview is taking too long to answer. The map and routes still work. Try again in a moment.", ne: "सहरको अवस्था आउन धेरै समय लाग्यो। नक्सा र यात्रा योजना चलिरहेका छन्। केही बेरमा फेरि प्रयास गर्नुहोस्।" },
  overviewUnavailableHelp: { en: "The map and routes still work. Try again in a moment.", ne: "नक्सा र यात्रा योजना चलिरहेका छन्। केही बेरमा फेरि प्रयास गर्नुहोस्।" },
  tryAgain: { en: "Try again", ne: "फेरि प्रयास गर्नुहोस्" },
  quietCity: { en: "No problems reported right now", ne: "अहिले कुनै समस्या रिपोर्ट भएको छैन" },
  quietCityHelp: { en: "No closed or blocked roads, and no open reports in view.", ne: "कुनै बन्द वा अवरुद्ध सडक र खुला रिपोर्ट छैन।" },
  noAreaLocation: { en: "This area has no place on the map yet.", ne: "यो क्षेत्रको स्थान नक्सामा भेटिएन।" },
  // my reports and profile
  myReports: { en: "My reports", ne: "मेरा रिपोर्टहरू" },
  profile: { en: "Profile", ne: "प्रोफाइल" },
  noReportsYet: { en: "You have not reported anything yet.", ne: "तपाईंले अहिलेसम्म केही रिपोर्ट गर्नुभएको छैन।" },
  reportOne: { en: "Report a problem", ne: "समस्या रिपोर्ट गर्नुहोस्" },
  signInForReports: { en: "Sign in to see your reports", ne: "आफ्ना रिपोर्ट हेर्न साइन इन गर्नुहोस्" },
  reportsLoadFailed: { en: "Your reports could not be loaded", ne: "तपाईंका रिपोर्ट लोड हुन सकेनन्" },
  afterPhoto: { en: "See the after photo", ne: "मर्मतपछिको फोटो हेर्नुहोस्" },
  roadNow: { en: "Road now", ne: "सडकको अवस्था" },
  language: { en: "Language", ne: "भाषा" },
  yourAccount: { en: "Your account", ne: "तपाईंको खाता" },
  municipalityLabel: { en: "Municipality", ne: "नगरपालिका" },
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
  movePin: { en: "Choose where it is: use your location, or pick it on the map.", ne: "यो कहाँ छ भनेर छान्नुहोस्: आफ्नो स्थान प्रयोग गर्नुहोस्, वा नक्सामा छान्नुहोस्।" },
  hintSetLocation: { en: "Set the location: tap “Use my location” or “Pick on map”.", ne: "स्थान राख्नुहोस्: “मेरो स्थान प्रयोग गर्नुहोस्” वा “नक्सामा छान्नुहोस्” छुनुहोस्।" },
  hintChooseCategory: { en: "Choose what happened.", ne: "के भयो भनेर छान्नुहोस्।" },
  hintSignIn: { en: "Sign in to send.", ne: "पठाउन साइन इन गर्नुहोस्।" },
  hintPhotoUploading: { en: "Photo still uploading…", ne: "फोटो अझै अपलोड हुँदैछ…" },
  hintPhotoFailed: { en: "The photo did not upload. Try again or remove it.", ne: "फोटो अपलोड भएन। फेरि प्रयास गर्नुहोस् वा हटाउनुहोस्।" },
  locating: { en: "Finding your location…", ne: "तपाईंको स्थान खोज्दै…" },
  gpsDenied: { en: "Location is blocked for this site. Allow it in your browser's site settings, or pick the place on the map.", ne: "यो साइटका लागि स्थान रोकिएको छ। ब्राउजरको साइट सेटिङमा अनुमति दिनुहोस्, वा नक्सामा ठाउँ छान्नुहोस्।" },
  gpsUnavailable: { en: "Your location can't be found right now. Pick the place on the map.", ne: "तपाईंको स्थान अहिले भेटिएन। नक्सामा ठाउँ छान्नुहोस्।" },
  gpsUnsupported: { en: "This browser can't share your location. Pick the place on the map.", ne: "यो ब्राउजरले स्थान बाँड्न सक्दैन। नक्सामा ठाउँ छान्नुहोस्।" },
  photoUploading: { en: "Uploading photo…", ne: "फोटो अपलोड गर्दै…" },
  photoUploaded: { en: "Photo uploaded", ne: "फोटो अपलोड भयो" },
  photoRetry: { en: "Try uploading again", ne: "फेरि अपलोड गर्न प्रयास गर्नुहोस्" },
  incReports: { en: "Reports: {n}", ne: "रिपोर्ट: {n}" },
  incPlace: { en: "Place", ne: "ठाउँ" },
  incTimeline: { en: "What happened", ne: "के भयो" },
  stepReported: { en: "Reported", ne: "रिपोर्ट गरियो" },
  stepCombined: { en: "Combined with another report", ne: "अर्को रिपोर्टसँग जोडियो" },
  stepVerified: { en: "Checked by the municipality", ne: "नगरपालिकाले जाँच्यो" },
  stepAcknowledged: { en: "Accepted", ne: "स्वीकार गरियो" },
  stepAssigned: { en: "Assigned to a team", ne: "टोलीलाई खटाइयो" },
  stepWorkStarted: { en: "Work started", ne: "काम सुरु भयो" },
  stepResolved: { en: "Marked fixed", ne: "ठीक भएको चिनो लगाइयो" },
  stepConfirmed: { en: "Confirmed by the reporter", ne: "रिपोर्ट गर्नेले पुष्टि गरे" },
  stepReopened: { en: "Reopened", ne: "फेरि खोलियो" },
  incOffice: { en: "Responsible office", ne: "जिम्मेवार कार्यालय" },
  incOfficeDraft: { en: "(not yet confirmed)", ne: "(अझै पुष्टि भएको छैन)" },
  incDue: { en: "Target date", ne: "लक्षित मिति" },
  incPhotos: { en: "Photos", ne: "फोटोहरू" },
  incAfterPhoto: { en: "After the fix", ne: "ठीक गरेपछि" },
  incNotes: { en: "Notes from the municipality", ne: "नगरपालिकाका टिप्पणी" },
  incSummaryLabel: { en: "Automatic summary", ne: "स्वचालित सारांश" },
  incSummaryNote: { en: "Written by the app from the facts above, not by a person.", ne: "माथिका तथ्यबाट एपले लेखेको, कुनै व्यक्तिले होइन।" },
  incMeToo: { en: "Me too", ne: "मैले पनि देखें" },
  incMeTooDone: { en: "Thanks. Your “me too” was counted as a report.", ne: "धन्यवाद। तपाईंको “मैले पनि देखें” रिपोर्टका रूपमा गनियो।" },
  incMeTooAlready: { en: "You already reported this problem.", ne: "तपाईंले यो समस्या पहिले नै रिपोर्ट गर्नुभएको छ।" },
  incMeTooSignIn: { en: "Sign in to say “me too”.", ne: "“मैले पनि देखें” भन्न साइन इन गर्नुहोस्।" },
  incMeTooClosed: { en: "This problem is already closed.", ne: "यो समस्या पहिले नै बन्द भइसकेको छ।" },
  incMeTooFar: { en: "You are too far from this problem to confirm it.", ne: "यो समस्या पुष्टि गर्न तपाईं धेरै टाढा हुनुहुन्छ।" },
  incMeTooFailed: { en: "That could not be sent. Try again.", ne: "त्यो पठाउन सकिएन। फेरि प्रयास गर्नुहोस्।" },
  incAvoid: { en: "Plan a route avoiding this", ne: "यसलाई छलेर बाटो योजना गर्नुहोस्" },
  incLoadFailed: { en: "This problem's details can't be loaded right now.", ne: "यो समस्याको विवरण अहिले लोड हुन सकेन।" },
  incLoading: { en: "Loading…", ne: "लोड हुँदैछ…" },
  incZoomHint: { en: "Tap a coloured square to zoom in to single problems.", ne: "एउटै समस्या हेर्न रंगीन वर्गमा थिचेर जुम गर्नुहोस्।" },
  avoidBanner: { en: "Avoiding the problem you picked.", ne: "तपाईंले छानेको समस्यालाई छल्दै।" },
  avoidBoth: { en: "Both routes pass close to that problem.", ne: "दुवै बाटो त्यो समस्याको नजिकबाट जान्छन्।" },
  avoidChanged: { en: "Showing the route that stays away from it.", ne: "त्यसबाट टाढा रहने बाटो देखाइँदैछ।" },
  avoidClear: { en: "This route stays away from it.", ne: "यो बाटो त्यसबाट टाढा रहन्छ।" },
  movePinMap: { en: "Move the map to put the pin on the problem.", ne: "समस्या भएको ठाउँमा पिन राख्न नक्सा सार्नुहोस्।" },
  sending: { en: "Sending…", ne: "पठाउँदै…" },
  thanks: { en: "Report sent. Thank you.", ne: "रिपोर्ट पठाइयो। धन्यवाद।" },
  signInToReport: { en: "Sign in to send a report", ne: "रिपोर्ट पठाउन साइन इन गर्नुहोस्" },
  setPin: { en: "Use this spot", ne: "यो ठाउँ प्रयोग गर्नुहोस्" },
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
type Keys = keyof typeof WORDS | keyof typeof STAFF_WORDS | keyof typeof ROUND_WORDS | keyof typeof ADMIN_WORDS | keyof typeof OFFICIAL_WORDS | keyof typeof ROADCONTROL_WORDS;
const ALL_WORDS = { ...WORDS, ...STAFF_WORDS, ...ROUND_WORDS, ...ADMIN_WORDS, ...OFFICIAL_WORDS, ...ROADCONTROL_WORDS } as Record<Keys, { en: string; ne: string }>;
export type WordKey = Keys;

export const tr = (lang: Lang, key: WordKey, vars?: Record<string, string | number>): string => {
  let text: string = ALL_WORDS[key][lang];
  for (const [name, value] of Object.entries(vars ?? {})) text = text.replaceAll(`{${name}}`, String(value));
  return text;
};
export function useT() { const lang = useLang(); return { lang, t: (key: WordKey, vars?: Record<string, string | number>) => tr(lang, key, vars) }; }
