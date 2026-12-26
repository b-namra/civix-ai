import { apiRequest } from "./http";
import { officialToken } from "./road-updates";

export interface MyReport {
  observation_id: string;
  category: string;
  description: string | null;
  latitude: number;
  longitude: number;
  observed_at: string | null;
  received_at: string | null;
  incident: null | {
    id: string; status: string; resolved_at: string | null;
    resolution: null | { resolution_type: string; note: string | null; after_photo_recorded: boolean; after_photo_url: string | null };
  };
  road_status: null | { status: string; label: string; confidence: number | null };
}

/** GET /observations/mine: the signed-in person's reports, newest first, with where each one stands. */
export function listMyReports(): Promise<MyReport[]> {
  const token = officialToken.get();
  return apiRequest("/observations/mine?limit=100", { headers: token ? { Authorization: `Bearer ${token}` } : {} });
}

export type ReportStage = "received" | "reviewing" | "assigned" | "fixing" | "fixed" | "closed";
/** The plain-words stage of an incident status. A report not yet processed has no incident. */
export function stageOf(status: string | undefined): ReportStage {
  switch (status) {
    case "VERIFIED": case "ACKNOWLEDGED": return "reviewing";
    case "ASSIGNED": return "assigned";
    case "IN_PROGRESS": case "REOPENED": return "fixing";
    case "RESOLVED": return "fixed";
    case "DISMISSED": return "closed";
    default: return "received";
  }
}
export const STAGE_WORDS: Record<ReportStage, { en: string; ne: string }> = {
  received: { en: "Received", ne: "प्राप्त भयो" },
  reviewing: { en: "Being reviewed", ne: "समीक्षा हुँदैछ" },
  assigned: { en: "Sent to a team", ne: "टोलीलाई पठाइयो" },
  fixing: { en: "Being fixed", ne: "मर्मत हुँदैछ" },
  fixed: { en: "Fixed", ne: "मर्मत भयो" },
  closed: { en: "Closed", ne: "बन्द गरियो" },
};
