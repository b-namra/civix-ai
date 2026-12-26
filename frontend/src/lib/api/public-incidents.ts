import { apiRequest } from "./http";
import { officialToken } from "./road-updates";

export type PublicStep = "reported" | "combined" | "verified" | "acknowledged" | "assigned" | "work_started" | "resolved" | "confirmed_by_reporter" | "reopened";

/** One pin at street zoom, from GET /public/incidents. Positions are rounded to about 50 m. */
export interface PublicPin {
  id: string;
  category: string;
  report_category: string;
  latitude: number | null;
  longitude: number | null;
  status: string;
  report_count: number;
  severity_band: "low" | "medium" | "high" | string;
  last_update: string | null;
}
export interface PublicPins { too_large: boolean; incidents: PublicPin[]; message?: string }

export interface PublicIncident {
  id: string;
  report_category: string;
  place_name: string | null;
  latitude: number | null;
  longitude: number | null;
  first_reported_at: string | null;
  report_count: number;
  status: string;
  severity_band: string;
  timeline: { step: PublicStep; at: string }[];
  responsible_office: { name: string; confirmed: boolean } | null;
  due_at: string | null;
  public_notes: { at: string; text: string }[];
  /** Per photo only the day it was taken (Nepal time) and the road: never a position or a time of day. */
  photos: { url: string; expires_at?: string; taken_on?: string | null; road_name?: string | null }[];
  after_photo: { url: string; expires_at?: string } | null;
  summary: { kind: "auto-summary"; text: string };
}

/** The widest box the server answers for (it says "too_large" beyond this). */
export const MAX_BOX_M = 2000;
/** [west, south, east, north]. */
export type Box = [number, number, number, number];

export function boxMetres([west, south, east, north]: Box): { width: number; height: number } {
  const middle = ((south + north) / 2) * (Math.PI / 180);
  return { width: (east - west) * 111_320 * Math.cos(middle), height: (north - south) * 110_540 };
}
export const boxIsStreetLevel = (box: Box) => { const { width, height } = boxMetres(box); return Math.max(width, height) <= MAX_BOX_M; };
/** A stable key for a box, rounded to about 100 m, so a small pan does not refetch. */
export const boxKey = (box: Box) => box.map((n) => n.toFixed(3)).join(",");

export function getPublicPins(box: Box, opts: { category?: string | null; window?: "24h" | "7d" | "30d" | "90d" } = {}, signal?: AbortSignal): Promise<PublicPins> {
  const params = new URLSearchParams({ bbox: box.map((n) => n.toFixed(5)).join(","), window: opts.window ?? "30d" });
  if (opts.category) params.append("category", opts.category);
  return apiRequest(`/public/incidents?${params}`, { signal });
}
export const getPublicIncident = (id: string, signal?: AbortSignal): Promise<PublicIncident> => apiRequest(`/public/incidents/${encodeURIComponent(id)}`, { signal });

export interface MeTooResult { duplicate: boolean; report_count?: number }
/** "I saw this too": counts as one more report of the incident. Needs a signed-in account. */
export function meToo(id: string): Promise<MeTooResult> {
  const token = officialToken.get();
  return apiRequest(`/incidents/${encodeURIComponent(id)}/me-too`, { method: "POST", headers: token ? { Authorization: `Bearer ${token}` } : {}, body: JSON.stringify({}) });
}

/** The colour of a pin: green once fixed, else by how serious it looks. */
export function pinColour(pin: Pick<PublicPin, "status" | "severity_band">): string {
  if (pin.status === "RESOLVED") return "#808080";
  return pin.severity_band === "high" ? "#d92d3a" : pin.severity_band === "medium" ? "#e8590c" : "#d19a00";
}

export function pinsToFeatures(pins: PublicPin[]): GeoJSON.FeatureCollection {
  return {
    type: "FeatureCollection",
    features: pins.filter((p) => p.latitude !== null && p.longitude !== null).map((p) => ({
      type: "Feature", properties: { id: p.id, colour: pinColour(p), count: p.report_count },
      geometry: { type: "Point", coordinates: [p.longitude as number, p.latitude as number] },
    })),
  };
}
