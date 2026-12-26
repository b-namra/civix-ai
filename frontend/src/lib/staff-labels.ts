import type { Lang, WordKey } from "./i18n";
import { REPORT_CATEGORIES } from "./api/report";
import { tr } from "./i18n";

const STATUS: Record<string, WordKey> = { DETECTED: "stDetected", UNVERIFIED: "stUnverified", VERIFIED: "stVerified", ACKNOWLEDGED: "stAcknowledged", ASSIGNED: "stAssigned", IN_PROGRESS: "stInProgress", RESOLVED: "stResolved", REOPENED: "stReopened", DISMISSED: "stDismissed" };
const SEVERITY: Record<string, WordKey> = { critical: "sevCritical", high: "sevHigh", moderate: "sevModerate", low: "sevLow", informational: "sevInformational" };
const EXTRA_CATEGORY: Record<string, WordKey> = { POTHOLE: "catPothole", FLOOD: "catFlood", FALLEN_TREE: "catTree" };
const nice = (value: string) => value.replaceAll("_", " ").toLowerCase().replace(/^./, (c) => c.toUpperCase());

export const statusWord = (lang: Lang, status: string) => (STATUS[status] ? tr(lang, STATUS[status]) : nice(status));
export const severityWord = (lang: Lang, severity: string) => (SEVERITY[severity] ? tr(lang, SEVERITY[severity]) : nice(severity));
export function categoryWord(lang: Lang, category: string): string {
  const tile = REPORT_CATEGORIES.find((c) => c.api === category);
  if (tile) return tile[lang];
  return EXTRA_CATEGORY[category] ? tr(lang, EXTRA_CATEGORY[category]) : nice(category);
}

const KINDS = ["CLOSED", "VEHICLE_RESTRICTION", "ONE_WAY", "SLOW"];
const CAUSES = ["CONSTRUCTION", "WATERLOGGING", "FLOOD", "FALLEN_TREE", "ACCIDENT", "LANDSLIDE", "EVENT", "OTHER"];
/** A road update's type and cause in the chosen language. */
export const kindWord = (lang: Lang, kind: string) => (KINDS.includes(kind) ? tr(lang, `kind${kind}` as WordKey) : nice(kind));
export const causeWord = (lang: Lang, cause: string) => (CAUSES.includes(cause) ? tr(lang, `cause${cause}` as WordKey) : nice(cause));

/** Words for a review or public state. AI_PROVISIONAL means only "not confirmed yet": no AI may have been involved. */
const STATE_WORDS: Record<string, { en: string; ne: string }> = { AI_PROVISIONAL: { en: "Not confirmed yet", ne: "अझै पुष्टि भएको छैन" } };
export const stateWord = (lang: Lang, state: string) => STATE_WORDS[state]?.[lang] ?? state.replaceAll("_", " ");
