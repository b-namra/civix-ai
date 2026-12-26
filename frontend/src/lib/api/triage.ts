import { apiRequest } from "./http";
import { officialToken } from "./road-updates";
import type { Lang } from "@/lib/i18n";

/** Suggested severity and priority by visible rules, and staff's own values (docs/api-changes.md section 31). Never AI. */
export type TriageSource = "STAFF" | "SUGGESTED_BY_RULES" | "NOT_SCORED";
export interface TriageValue { value: number | null; source: TriageSource | string; band?: "low" | "medium" | "high" | string }
export interface TriageReason { points: number; text: string }
export interface TriageSuggestion {
  status: "SCORED" | "NOT_SCORED" | string;
  label: string;
  basis: string;
  rules_version: string;
  why_not: string | null;
  severity: { value: number; points: number; band: string; reasons: TriageReason[] } | null;
  priority: { value: number; points: number; reasons: TriageReason[] } | null;
  missing: string[];
  computed_at: string | null;
}
export interface Triage { severity: TriageValue; priority: TriageValue; suggestion: TriageSuggestion }

function staff<T>(path: string, init?: RequestInit): Promise<T> {
  const token = officialToken.get();
  return apiRequest<T>(path, { ...init, headers: { ...(token ? { Authorization: `Bearer ${token}` } : {}), ...init?.headers } });
}

/** The staff queue in priority order (staff value first, then the suggestion, "Not scored yet" last): id → triage and rank. */
export async function getTriageQueue(): Promise<Map<string, { triage: Triage; rank: number }>> {
  const out = new Map<string, { triage: Triage; rank: number }>();
  for (let offset = 0; offset < 1000; offset += 200) {
    const page = await staff<{ total: number; items: Array<{ id: string; triage: Triage }> }>(`/staff/queue?sort=priority&limit=200&offset=${offset}`);
    page.items.forEach((item, i) => out.set(item.id, { triage: item.triage, rank: offset + i }));
    if (offset + page.items.length >= page.total || page.items.length === 0) break;
  }
  return out;
}

export const getIncidentTriage = async (incidentId: string): Promise<Triage | null> =>
  (await staff<{ incident?: { triage?: Triage } }>(`/incidents/${encodeURIComponent(incidentId)}/inspector`)).incident?.triage ?? null;

/** Set or clear staff's own values (0 to 1). Leave a field out to keep it; null clears it. */
export const setIncidentPriority = (incidentId: string, body: { severity?: number | null; priority?: number | null; reason?: string }) =>
  staff<{ id: string; triage: Triage }>(`/incidents/${encodeURIComponent(incidentId)}/priority`, { method: "PUT", body: JSON.stringify(body) });

const W = {
  suggested: { en: "Suggested by rules", ne: "नियमअनुसार सुझाइएको" },
  staff: { en: "Set by staff", ne: "कर्मचारीले राखेको" },
  notScored: { en: "Not scored yet", ne: "अझै अंक दिइएको छैन" },
  priority: { en: "Priority", ne: "प्राथमिकता" },
  severity: { en: "Severity", ne: "गम्भीरता" },
  low: { en: "low", ne: "कम" }, medium: { en: "medium", ne: "मध्यम" }, high: { en: "high", ne: "उच्च" },
  missing: { en: "Not known yet", ne: "अझै थाहा नभएको" },
  why: { en: "Why this priority?", ne: "यो प्राथमिकता किन?" },
  severityWhy: { en: "Severity", ne: "गम्भीरता" },
  rulesNote: { en: "Suggested by visible rules from the reports, photo check, road and nearby places. It only orders the queue; staff decide.", ne: "रिपोर्ट, फोटो जाँच, सडक र नजिकका ठाउँबाट देखिने नियमअनुसार सुझाइएको। यसले लाइन मात्र मिलाउँछ; निर्णय कर्मचारीले गर्छन्।" },
  staffOverrides: { en: "Staff set their own value; the rules' suggestion is shown below for reference.", ne: "कर्मचारीले आफ्नै मान राखेका छन्; नियमको सुझाव तल हेर्नका लागि छ।" },
  setOwn: { en: "Set your own value", ne: "आफ्नै मान राख्नुहोस्" },
  reason: { en: "Reason", ne: "कारण" },
  save: { en: "Save", ne: "सुरक्षित गर्नुहोस्" },
  clear: { en: "Use the suggestion", ne: "सुझाव प्रयोग गर्नुहोस्" },
  saved: { en: "Saved", ne: "सुरक्षित भयो" },
  failed: { en: "Couldn't save this. Please try again.", ne: "यो सुरक्षित गर्न सकिएन। कृपया फेरि प्रयास गर्नुहोस्।" },
  outOf: { en: "0 to 100", ne: "० देखि १००" },
} as const;
export type TriageWord = keyof typeof W;
export const triageWord = (k: TriageWord, lang: Lang) => W[k][lang];

/** 0.58 → "58". */
export const points = (v: number | null | undefined) => (v == null ? null : String(Math.round(v * 100)));
export const sourceWord = (v: TriageValue, lang: Lang) => triageWord(v.source === "STAFF" ? "staff" : v.source === "SUGGESTED_BY_RULES" ? "suggested" : "notScored", lang);
export const bandWord = (band: string | undefined, lang: Lang) => (band === "low" || band === "medium" || band === "high" ? triageWord(band, lang) : "");
