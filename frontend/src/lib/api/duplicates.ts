import { apiRequest } from "./http";
import { officialToken } from "./road-updates";

export interface DuplicateCandidate {
  id: string;
  category: string;
  status: string;
  latitude: number | null;
  longitude: number | null;
  observation_count: number;
  first_seen_at: string | null;
  last_seen_at: string | null;
  /** How alike the pipeline thought the two are, 0 to 1. */
  score: number;
  reasons: unknown[];
  distance_m: number | null;
  signal_count: number | null;
}
export interface DuplicateItem extends Omit<DuplicateCandidate, "score" | "reasons" | "distance_m" | "signal_count"> { candidates: DuplicateCandidate[] }
export interface MergeResult { merge_id: string; source_incident_id: string; target_incident_id: string; observations_moved: number }

function staff<T>(path: string, init?: RequestInit): Promise<T> {
  const token = officialToken.get();
  return apiRequest<T>(path, { ...init, headers: { ...(token ? { Authorization: `Bearer ${token}` } : {}), ...init?.headers } });
}
const post = <T>(path: string, body: object) => staff<T>(path, { method: "POST", body: JSON.stringify(body) });

/** Incidents the pipeline flagged as possible duplicates, with what each might duplicate. */
export const listDuplicates = (): Promise<DuplicateItem[]> => staff("/duplicates");
/** Move this incident's reports onto another incident. Needs a reason of at least 4 characters. */
export const mergeIncident = (id: string, targetId: string, reason: string) => post<MergeResult>(`/duplicates/${id}/merge`, { target_incident_id: targetId, reason });
export const keepSeparate = (id: string, reason: string) => post<{ incident_id: string; decision: string }>(`/duplicates/${id}/keep-separate`, { reason });
export const undoMerge = (mergeId: string, reason: string) => post<{ merge_id: string; observations_restored: number }>(`/duplicates/merges/${mergeId}/undo`, { reason });
/** Undo an automatic merge: this report becomes an incident of its own. */
export const splitReport = (observationId: string, reason: string) => post<{ new_incident_id: string; from_report_count: number }>(`/duplicates/observations/${observationId}/split`, { reason });

/** The reason the server wants on every merge, split and undo. */
export const MIN_REASON = 4;
export const reasonOk = (reason: string) => reason.trim().length >= MIN_REASON;
