/** Place search, trip planning and the live trip, on the endpoints the web app uses. */
import { apiRequest } from "../api/http";

export type Vehicle = "CAR" | "MOTORCYCLE" | "FOOT";
export interface LatLon {
  lat: number;
  lon: number;
}

export interface Place {
  id: string;
  name: string;
  secondary_name: string | null;
  kind: string;
  label: string;
  lat: number;
  lon: number;
  distance_m: number | null;
}
/** A start or end point: a search result, a pin on the map, or the phone's position. */
export interface Stop {
  name: string;
  detail?: string | null;
  lat: number;
  lon: number;
  source: "search" | "map" | "gps";
}

export interface RouteSegment {
  id: string;
  physical_segment_id: string;
  name: string;
  highway_class: string;
  length_m: number;
  access: string;
  partial: boolean;
}
export interface LiveRoute {
  id: string;
  vehicle: Vehicle;
  geometry: { type: "LineString"; coordinates: number[][] };
  distance_m: number;
  /** Estimated from configured speeds, not measured traffic. */
  duration_seconds: number;
  road_segments: RouteSegment[];
  warnings: string[];
  depart_at?: string | null;
  arrive_at?: string | null;
  explanation?: { type: string; message: string }[];
}

export interface Blockage {
  road: string;
  message: string;
  cause: string | null;
  kind: string | null;
  expected_end_at: string | null;
  seconds_ahead: number;
}
export interface Proposal {
  id: string;
  kind: "BLOCKED_AHEAD" | "FASTER_ROUTE" | "NO_ROUTE";
  message: string;
  blockage: Blockage | null;
  old_eta: string | null;
  new_eta: string | null;
  saving_s: number | null;
  retry_after: string | null;
  route: LiveRoute | null;
}
export interface TripStatus {
  trip_id: string;
  revision: number;
  state: "OK" | "BLOCKED_AHEAD" | "NO_ROUTE";
  route_id: string;
  progress_s: number;
  remaining_s: number;
  eta: string;
  blockage: Blockage | null;
  proposal: Proposal | null;
  route: LiveRoute | null;
}

export interface StretchAssessment {
  road_stretch_id: string;
  status: "CLOSED" | "LIKELY_BLOCKED" | "CAUTION" | "OPEN" | "UNKNOWN";
  /** 0 to 1: how sure the rules are, from the evidence they hold. */
  confidence: number;
  reasons: { code: string; text: string; source: string }[];
  computed_at: string;
}

export function searchPlaces(q: string, near?: LatLon, signal?: AbortSignal): Promise<Place[]> {
  const params = new URLSearchParams({ q, limit: "8" });
  if (near) {
    params.set("lat", near.lat.toFixed(5));
    params.set("lon", near.lon.toFixed(5));
  }
  return apiRequest(`/places/search?${params}`, { auth: false, signal });
}
export const nearestPlace = (at: LatLon, signal?: AbortSignal): Promise<Place | null> =>
  apiRequest(`/places/nearest?lat=${at.lat.toFixed(5)}&lon=${at.lon.toFixed(5)}`, { auth: false, signal });

/** Leave `departAt` out to leave now. The server judges each road at the time you would reach it. */
export const planRoute = (
  origin: LatLon,
  destination: LatLon,
  vehicle: Vehicle,
  departAt?: string,
  mode: "FASTEST" | "SAFEST" = "FASTEST",
  signal?: AbortSignal,
): Promise<LiveRoute> =>
  apiRequest("/routes/plan", {
    method: "POST",
    auth: false,
    signal,
    timeoutMs: 45_000,
    body: JSON.stringify({ origin, destination, vehicle, mode, ...(departAt ? { depart_at: departAt } : {}) }),
  });

const trip = (id: string) => `/routes/${encodeURIComponent(id)}`;
export const getTripStatus = (id: string): Promise<TripStatus> => apiRequest(`${trip(id)}/live`, { auth: false });
export const postTripPosition = (id: string, at: LatLon): Promise<TripStatus> =>
  apiRequest(`${trip(id)}/position`, { method: "POST", auth: false, body: JSON.stringify(at) });
export const acceptProposal = (id: string, proposalId: string): Promise<TripStatus> =>
  apiRequest(`${trip(id)}/accept`, { method: "POST", auth: false, body: JSON.stringify({ proposal_id: proposalId }) });
export const keepRoute = (id: string, proposalId: string): Promise<TripStatus> =>
  apiRequest(`${trip(id)}/keep`, { method: "POST", auth: false, body: JSON.stringify({ proposal_id: proposalId }) });
export const tripEventsPath = (id: string) => `${trip(id)}/events`;

export const getStretchAssessment = (id: string): Promise<StretchAssessment> =>
  apiRequest(`/routing/stretches/${encodeURIComponent(id)}/assessment`, { auth: false });
