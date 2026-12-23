/** Turn the API's "my reports" rows into the app's own shape. Pure, so it is tested alone. */
import type { MyIncident, MyReport, PhotoAi, RoadStatus } from "./status";

export interface MineRow {
  observation_id: string;
  client_id: string | null;
  category: string | null;
  description: string | null;
  latitude: number | null;
  longitude: number | null;
  observed_at: string | null;
  received_at: string | null;
  incident: {
    id: string;
    status: string;
    resolved_at: string | null;
    confirmed_by_reporter: boolean;
    can_respond: boolean;
    respond_until: string | null;
    resolution: {
      resolution_type: string | null;
      note: string | null;
      after_photo_recorded: boolean;
      after_photo_url: string | null;
    } | null;
  } | null;
  road_status?: RoadStatusRow | null;
  photo_ai?: PhotoAiRow | null;
}

export interface PhotoAiRow {
  status?: string;
  detections?: { class?: string; category?: string | null; confidence?: number }[];
}

const AI_STATUSES = new Set(["assessed", "pending", "failed", "not_assessed"]);

/** Read the photo check if the API sent one; an unknown status gives null (nothing shown). */
export function photoAiFromApi(row: PhotoAiRow | null | undefined): PhotoAi | null {
  if (!row || typeof row.status !== "string" || !AI_STATUSES.has(row.status)) return null;
  return {
    status: row.status as PhotoAi["status"],
    detections: (row.detections ?? [])
      .filter((d) => typeof d.confidence === "number")
      .map((d) => ({ label: d.class ?? "", category: d.category ?? null, confidence: d.confidence as number })),
  };
}

/** The road verdict as the API words it: reasons may be bare codes or `{code, text, ...}`. */
export interface RoadStatusRow {
  status: string;
  confidence?: number | null;
  reasons?: (string | { code: string })[] | null;
}

const ROAD_STATUSES = new Set(["CLOSED", "LIKELY_BLOCKED", "CAUTION", "OPEN", "UNKNOWN"]);

/**
 * Read a road status if the API sent one. A missing field, or a status the app does not
 * know, gives null: the app shows nothing rather than guessing.
 */
export function roadStatusFromApi(row: RoadStatusRow | null | undefined): RoadStatus | null {
  if (!row || typeof row.status !== "string" || !ROAD_STATUSES.has(row.status)) return null;
  return {
    status: row.status as RoadStatus["status"],
    confidence: typeof row.confidence === "number" ? row.confidence : 0,
    reasons: (row.reasons ?? []).map((reason) => (typeof reason === "string" ? reason : reason.code)),
  };
}

export function reportFromApi(row: MineRow): MyReport {
  const incident = row.incident;
  const mapped: MyIncident | null = incident && {
    id: incident.id,
    status: incident.status,
    resolvedAt: incident.resolved_at,
    confirmedByReporter: incident.confirmed_by_reporter,
    canRespond: incident.can_respond,
    respondUntil: incident.respond_until,
    resolution: incident.resolution && {
      resolutionType: incident.resolution.resolution_type,
      note: incident.resolution.note,
      afterPhotoRecorded: incident.resolution.after_photo_recorded,
      afterPhotoUrl: incident.resolution.after_photo_url,
    },
  };
  return {
    observationId: row.observation_id,
    clientId: row.client_id,
    category: row.category,
    description: row.description,
    latitude: row.latitude,
    longitude: row.longitude,
    observedAt: row.observed_at,
    receivedAt: row.received_at,
    incident: mapped,
    photoAi: photoAiFromApi(row.photo_ai),
    roadStatus: roadStatusFromApi(row.road_status ?? (incident as { road_status?: RoadStatusRow } | null)?.road_status),
  };
}
