import { apiRequest } from "./http";
import { officialToken } from "./road-updates";

export interface InspectorPhoto { media_asset_id: string; url: string | null; mime_type: string; shown_publicly: boolean }
export interface InspectorReport { observation_id: string; description: string | null; photos: InspectorPhoto[] }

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
export const allPhotos = (reports: InspectorReport[]) => reports.flatMap((r) => r.photos.map((photo) => ({ ...photo, observationId: r.observation_id })));
