import { demoDataset } from "@/data/demo";
import type { CivixDataset, Facility, Incident, Observation, Severity } from "@/types";
import { assignmentFromEvents } from "./assignment";
import { toApiError } from "./http";
import { officialToken } from "./road-updates";

const API_URL = process.env.NEXT_PUBLIC_CIVIX_API_URL ?? "http://localhost:8000/api/v1";
const DATA_MODE = process.env.NEXT_PUBLIC_CIVIX_DATA_MODE ?? "demo";

/** In demo mode nothing is sent to a server, so no real photo is needed. */
export const isDemoData = DATA_MODE === "demo";
/** Photo types the server accepts for uploads, and its default size limit. */
export const UPLOAD_TYPES = ["image/jpeg", "image/png"];
export const MAX_UPLOAD_BYTES = 25 * 1024 * 1024;

interface ApiIncident {
  id: string;
  canonical_category: string;
  location: { latitude: number; longitude: number } | null;
  status: string;
  severity_score: number | null;
  impact_score: number | null;
  priority_score: number | null;
  confidence: number | null;
  first_seen_at: string | null;
  last_seen_at: string | null;
  observation_count: number;
  assigned_authority: string | null;
  created_at: string;
  updated_at: string;
  events: Array<{ id: string; event_type: string; previous_state?: string; new_state?: string; actor?: string; timestamp: string; metadata?: Record<string, unknown> }>;
}

interface ApiObservation {
  id: string;
  source_type: string;
  source_provider_id: string | null;
  data_type: string;
  event_category: string | null;
  location: { latitude: number; longitude: number } | null;
  observed_at: string | null;
  received_at: string | null;
  description: string | null;
  model_confidence: number | null;
  source_confidence: number | null;
  provenance: Record<string, unknown> | null;
  freshness_metadata: Record<string, unknown> | null;
  created_at: string;
  incident_id: string | null;
}

interface ApiFacility {
  id: string;
  osm_id: string;
  name: string | null;
  facility_type: string;
  location: { latitude: number; longitude: number } | null;
  metadata: Record<string, unknown> | null;
  created_at: string;
  updated_at: string;
}

function severityFromScore(score: number | null): Severity {
  if ((score ?? 0) >= 0.85) return "critical";
  if ((score ?? 0) >= 0.7) return "high";
  if ((score ?? 0) >= 0.45) return "moderate";
  if ((score ?? 0) > 0) return "low";
  return "informational";
}

function fromApi(item: ApiIncident): Incident {
  const category = item.canonical_category.replaceAll("_", " ");
  return {
    id: item.id, title: category.toLowerCase().replace(/^./, (c) => c.toUpperCase()), category: item.canonical_category,
    locationName: item.location ? `${item.location.latitude.toFixed(4)}°N, ${item.location.longitude.toFixed(4)}°E` : "Location unavailable",
    location: item.location ?? { latitude: 27.7, longitude: 85.325 }, status: item.status,
    severity: severityFromScore(item.severity_score), severityScore: item.severity_score ?? 0,
    priorityScore: item.priority_score ?? 0, confidence: item.confidence ?? 0,
    firstDetected: item.first_seen_at ?? item.created_at, updatedAt: item.updated_at,
    observationCount: item.observation_count, assignedAuthority: item.assigned_authority ?? undefined, assignment: assignmentFromEvents(item.events),
    summary: "Persisted incident from the Civix incident correlation service.", affectedInfrastructure: [], nearbyFacilities: [], riskFactors: [],
    provenance: { provider: "Civix incident service", observedAt: item.last_seen_at ?? item.updated_at, fetchedAt: new Date().toISOString(), freshness: "fresh", confidence: item.confidence ?? undefined, transformation: "Canonical persisted incident response." },
    timeline: item.events.map((event) => ({ id: event.id, timestamp: event.timestamp, title: event.event_type.replaceAll("_", " "), detail: event.previous_state && event.new_state ? `${event.previous_state} → ${event.new_state}` : undefined, source: event.actor ?? "Civix system", kind: "derived" })),
  };
}

function observationFromApi(item: ApiObservation): Observation {
  const timestamp = item.observed_at ?? item.received_at ?? item.created_at;
  return {
    id: item.id,
    timestamp,
    source: item.source_provider_id ?? item.source_type,
    type: item.data_type,
    locationName: item.location ? `${item.location.latitude.toFixed(4)}°N, ${item.location.longitude.toFixed(4)}°E` : "Location unavailable",
    location: item.location ?? { latitude: 27.7, longitude: 85.325 },
    confidence: item.model_confidence ?? item.source_confidence ?? 0,
    linkedIncident: item.incident_id ?? undefined,
    indicator: item.description ?? item.event_category?.replaceAll("_", " ") ?? "Observation",
    normalized: true,
    provenance: {
      provider: item.source_provider_id ?? item.source_type,
      observedAt: timestamp,
      fetchedAt: new Date().toISOString(),
      freshness: "fresh",
      confidence: item.source_confidence ?? undefined,
      transformation: "Serialized from a persisted Civix observation.",
    },
  };
}

function facilityFromApi(item: ApiFacility): Facility {
  const supported: Facility["type"][] = ["hospital", "police", "fire", "school", "bridge", "government", "evacuation"];
  const type = supported.includes(item.facility_type as Facility["type"]) ? item.facility_type as Facility["type"] : "government";
  return {
    id: item.id,
    name: item.name ?? `${item.facility_type.replaceAll("_", " ")} facility`,
    type,
    locationName: item.location ? `${item.location.latitude.toFixed(4)}°N, ${item.location.longitude.toFixed(4)}°E` : "Location unavailable",
    location: item.location ?? { latitude: 27.7, longitude: 85.325 },
    status: "operational",
    access: "No current access restriction in persisted context",
    nearbyIncidentIds: [],
    provenance: { provider: "Civix PostGIS / OpenStreetMap", observedAt: item.updated_at, fetchedAt: new Date().toISOString(), freshness: "fresh", transformation: "Persisted critical facility geometry." },
  };
}

/** The one login: the signed-in official's bearer token, if there is one. Never logged. */
function bearer(): Record<string, string> {
  const token = officialToken.get();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, { ...init, headers: { Accept: "application/json", ...(init?.body ? { "Content-Type": "application/json" } : {}), ...bearer(), ...init?.headers } });
  // Keep the server's own words ("Incident is not ready for assignment"), not just "409 Conflict".
  if (!response.ok) throw toApiError(response.status, await response.text());
  return response.json() as Promise<T>;
}

/**
 * Upload a photo for later use (for example as a resolution after-photo) and return its
 * media asset id. The bytes go to the signed storage URL; the API only sees their hash.
 */
export async function uploadMediaAsset(file: Blob): Promise<string> {
  const bytes = new Uint8Array(await file.arrayBuffer());
  const digest = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", bytes)), (byte) => byte.toString(16).padStart(2, "0")).join("");
  const started = await request<{ media_asset_id: string; upload_url: string; required_content_type: string }>("/media/uploads", {
    method: "POST",
    body: JSON.stringify({ mime_type: file.type, size_bytes: bytes.byteLength, integrity_sha256: digest }),
  });
  const sent = await fetch(started.upload_url, { method: "PUT", headers: { "Content-Type": started.required_content_type }, body: bytes });
  if (!sent.ok) throw new Error(`Photo upload failed (${sent.status})`);
  // The server checks what actually arrived and deletes a file that does not match.
  await request(`/media/uploads/${started.media_asset_id}/complete`, { method: "POST" });
  return started.media_asset_id;
}

async function command<T>(path: string, payload: object): Promise<T | { demo: true }> {
  if (DATA_MODE === "demo") return { demo: true };
  return request<T>(path, { method: "POST", body: JSON.stringify(payload) });
}

export function reviewIncident(id: string, decision: "CONFIRMED" | "CORRECTED" | "REJECTED" | "NEEDS_EVIDENCE", evidenceNotes?: string) {
  return command(`/incidents/${id}/review`, { decision, evidence_notes: evidenceNotes });
}

export function changeIncidentVisibility(id: string, state: string, reasonCode?: string, explanation?: string) {
  return command(`/incidents/${id}/visibility`, { state, reason_code: reasonCode, explanation });
}

/** ASSIGNED -> IN_PROGRESS. The server only lets an in-progress incident be resolved. */
export function startIncidentWork(id: string, notes: string) {
  return command(`/incidents/${id}/start-work`, { notes });
}

export function assignIncident(id: string, team: string, notes: string) {
  return command(`/incidents/${id}/assignment`, { team, notes, due_at: new Date(Date.now() + 30 * 60_000).toISOString() });
}

/**
 * Mark an incident fixed. The server requires an after-photo (a media asset uploaded with
 * `uploadMediaAsset`) and a note, so a call without a photo is refused here, before sending.
 */
export function resolveIncident(id: string, resolutionType: string, notes: string, afterPhotoMediaAssetId?: string) {
  if (DATA_MODE !== "demo" && !afterPhotoMediaAssetId) {
    return Promise.reject(new Error("Resolving an incident needs an after-photo."));
  }
  return command(`/incidents/${id}/resolution`, { resolution_type: resolutionType, notes, after_photo_media_asset_id: afterPhotoMediaAssetId });
}

export async function draftApproveAndPublishAlert(id: string, draftText: string, severity: number) {
  const draft = await command<{ alert_id: string }>(`/incidents/${id}/actions/alerts`, { draft_text: draftText, severity, channels: ["IN_APP"] });
  if ("demo" in draft) return draft;
  await command(`/alerts/${draft.alert_id}/approval`, { approval_state: "APPROVED", explanation: "Human-reviewed municipal alert" });
  return command(`/alerts/${draft.alert_id}/approval`, { approval_state: "PUBLISHED", explanation: "Approved for geographically relevant public delivery" });
}

export async function getCivixDataset(): Promise<CivixDataset> {
  if (DATA_MODE === "demo") return demoDataset;
  // Incidents and observations are staff-only. Without a session, say so instead of asking
  // the API for something it will refuse (every public page loads this dataset).
  if (!officialToken.get()) throw new Error("Sign in as municipal staff to load operational data.");
  const [incidentRows, observationRows, facilityRows] = await Promise.all([
    request<ApiIncident[]>("/incidents"),
    request<ApiObservation[]>("/observations"),
    request<ApiFacility[]>("/gis/facilities"),
  ]);
  return {
    ...demoDataset,
    incidents: incidentRows.map(fromApi),
    observations: observationRows.map(observationFromApi),
    facilities: facilityRows.map(facilityFromApi),
    fetchedAt: new Date().toISOString(),
    demo: false,
  };
}

export async function getIncident(id: string): Promise<Incident | undefined> {
  if (DATA_MODE === "demo") return demoDataset.incidents.find((item) => item.id === id);
  try { return fromApi(await request<ApiIncident>(`/incidents/${id}`)); } catch { return undefined; }
}
