import { apiRequest } from "./http";
import { officialToken } from "./road-updates";
import type { CaptureView } from "./capture";

export interface InspectorPhoto { media_asset_id: string; url: string | null; mime_type: string; shown_publicly: boolean; position?: number; capture?: CaptureView | null }
/** One thing the damage detector found: its class, the report category it means, how sure it is, and where (0-1 fractions). */
export interface PhotoDetection { class: string; category: string | null; confidence: number; box?: number[]; media_asset_id?: string }
/** Photo AI's result for one photo of a report (GET /incidents/{id}/inspector, docs/api-changes.md). */
export interface PhotoResult { media_asset_id: string; position: number; status: "assessed" | "failed"; road_condition?: string | null; detections: PhotoDetection[] }
/** What photo AI said about a report's photos (null when the report has none). */
export interface PhotoAi {
  status: "assessed" | "pending" | "failed" | "not_assessed";
  photos: number;
  detections?: PhotoDetection[];
  model_version?: string | null;
  road_condition?: string | null;
  photos_assessed?: number;
  /** One entry per photo that has a result, in the report's photo order. No entry: not looked at yet. */
  per_photo?: PhotoResult[];
  reason?: string;
}
export interface InspectorReport { observation_id: string; description: string | null; photos: InspectorPhoto[]; photo_ai?: PhotoAi | null }

function staff<T>(path: string, init?: RequestInit): Promise<T> {
  const token = officialToken.get();
  return apiRequest<T>(path, { ...init, headers: { ...(token ? { Authorization: `Bearer ${token}` } : {}), ...init?.headers } });
}

/** The reports of an incident with their photos, as staff see them (GET /incidents/{id}/inspector). */
export const getInspectorReports = async (incidentId: string): Promise<InspectorReport[]> =>
  (await staff<{ reports: InspectorReport[] }>(`/incidents/${encodeURIComponent(incidentId)}/inspector`)).reports;

/** Show one report photo on the public problem page, or stop showing it. */
export const setPhotoPublic = (incidentId: string, mediaAssetId: string, show: boolean, reason?: string) =>
  staff<{ media_asset_id: string; shown_publicly: boolean }>(`/incidents/${encodeURIComponent(incidentId)}/photos/${encodeURIComponent(mediaAssetId)}/visibility`, { method: "POST", body: JSON.stringify({ public: show, reason }) });

/** All photos across the reports, in order, each with the report it came from. */
export const allPhotos = (reports: InspectorReport[]) => reports.flatMap((r) => {
  const position = (id: string, index: number) => r.photos.find((p) => p.media_asset_id === id)?.position ?? r.photo_ai?.per_photo?.find((p) => p.media_asset_id === id)?.position ?? index;
  return r.photos
    .map((photo, index) => ({ photo, at: position(photo.media_asset_id, index) }))
    .sort((a, b) => a.at - b.at)
    .map(({ photo }) => ({ ...photo, observationId: r.observation_id }));
});
