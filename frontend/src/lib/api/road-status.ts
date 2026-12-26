import { apiRequest } from "./http";

export interface StretchReason { code: string; text: string; source: string }
export interface StretchAssessment {
  road_stretch_id: string;
  status: "CLOSED" | "LIKELY_BLOCKED" | "CAUTION" | "OPEN" | "UNKNOWN";
  /** 0 to 1: how sure the rules are of the status, from the evidence they hold. */
  confidence: number;
  reasons: StretchReason[];
  computed_at: string;
}

/** The rules' current verdict on one road stretch, with the reasons behind it. */
export const getStretchAssessment = (id: string, signal?: AbortSignal): Promise<StretchAssessment> =>
  apiRequest(`/routing/stretches/${encodeURIComponent(id)}/assessment`, { signal });
