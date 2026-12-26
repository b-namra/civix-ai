import type { Coordinate } from "@/types/routing";
import type { LoginResult, Official, PublicRoadUpdate, RoadUpdate, RoadUpdateEvent, RoadUpdateInput, Selection, SpanSelection, TripStatus } from "@/types/road-updates";
import { API_URL, apiRequest } from "./http";

const CITIZEN_TOKEN_KEY = "civix.official.token";
const STAFF_TOKEN_KEY = "civix.staff.token";

/**
 * Two isolated apps share one backend: the citizen portal and the staff dashboard under /staff.
 * Each keeps its own session, so signing in to one never signs in to the other.
 */
const tokenKey = () => (typeof window !== "undefined" && window.location.pathname.startsWith("/staff") ? STAFF_TOKEN_KEY : CITIZEN_TOKEN_KEY);

/**
 * The session token lives in sessionStorage: it is gone when the tab closes and is never
 * sent as a cookie. The tradeoff is that a script injected into the page could read it,
 * so the server also expires sessions after a few hours and on logout.
 */
export const officialToken = {
  get: (): string | null => (typeof window === "undefined" ? null : window.sessionStorage.getItem(tokenKey())),
  set: (token: string) => { window.sessionStorage.setItem(tokenKey(), token); window.dispatchEvent(new Event("civix-auth")); },
  clear: () => { window.sessionStorage.removeItem(tokenKey()); window.dispatchEvent(new Event("civix-auth")); },
};

function authed<T>(path: string, init?: RequestInit): Promise<T> {
  const token = officialToken.get();
  return apiRequest<T>(path, { ...init, headers: { ...(token ? { Authorization: `Bearer ${token}` } : {}), ...init?.headers } });
}

export async function officialLogin(username: string, password: string): Promise<LoginResult> {
  const result = await apiRequest<LoginResult>("/auth/official/login", { method: "POST", body: JSON.stringify({ username, password }) });
  officialToken.set(result.token);
  return result;
}
export async function officialLogout(): Promise<void> {
  try { await authed<void>("/auth/official/logout", { method: "POST" }); } finally { officialToken.clear(); }
}
export const getOfficial = (): Promise<Official> => authed("/auth/official/me");

export const selectStretches = (body: { point: Coordinate } | { start: Coordinate; end: Coordinate }): Promise<Selection> =>
  authed("/official/road-updates/select", { method: "POST", body: JSON.stringify(body) });
/** Only the part of the road between two points, not whole stretches. */
export const selectSpan = (start: Coordinate, end: Coordinate, alternative = 0, signal?: AbortSignal, lengthM?: number): Promise<SpanSelection> =>
  authed("/official/road-updates/select", { method: "POST", body: JSON.stringify({ span: true, start, end, alternative, ...(lengthM ? { length_m: lengthM } : {}) }), signal });
export const listRoadUpdates = (): Promise<RoadUpdate[]> => authed("/official/road-updates");
export const createRoadUpdate = (input: RoadUpdateInput): Promise<RoadUpdate> =>
  authed("/official/road-updates", { method: "POST", body: JSON.stringify(input) });
export const editRoadUpdate = (id: string, version: number, changes: Partial<RoadUpdateInput>, reason?: string): Promise<RoadUpdate> =>
  authed(`/official/road-updates/${id}`, { method: "PATCH", body: JSON.stringify({ version, ...changes, reason }) });
export const endRoadUpdate = (id: string, version: number, reason?: string): Promise<RoadUpdate> =>
  authed(`/official/road-updates/${id}/end`, { method: "POST", body: JSON.stringify({ version, reason }) });
export const extendRoadUpdate = (id: string, version: number, expected_end_at: string, reason?: string): Promise<RoadUpdate> =>
  authed(`/official/road-updates/${id}/extend`, { method: "POST", body: JSON.stringify({ version, expected_end_at, reason }) });
export const roadUpdateHistory = (id: string): Promise<RoadUpdateEvent[]> => authed(`/official/road-updates/${id}/history`);

export const getPublicRoadUpdates = (): Promise<PublicRoadUpdate[]> => apiRequest("/road-updates/public");

// ------------------------------------------------------------------ live trips

export const tripEventsUrl = (tripId: string) => `${API_URL}/routes/${encodeURIComponent(tripId)}/events`;
/** Tell the server where the traveller is, so it judges the road still ahead from there. */
export const postTripPosition = (tripId: string, at: Coordinate): Promise<TripStatus> =>
  apiRequest(`/routes/${encodeURIComponent(tripId)}/position`, { method: "POST", body: JSON.stringify({ lat: at.lat, lon: at.lon }) });
export const getTripStatus = (tripId: string): Promise<TripStatus> => apiRequest(`/routes/${encodeURIComponent(tripId)}/live`);
export const acceptProposal = (tripId: string, proposalId: string): Promise<TripStatus> =>
  apiRequest(`/routes/${encodeURIComponent(tripId)}/accept`, { method: "POST", body: JSON.stringify({ proposal_id: proposalId }) });
export const keepRoute = (tripId: string, proposalId: string): Promise<TripStatus> =>
  apiRequest(`/routes/${encodeURIComponent(tripId)}/keep`, { method: "POST", body: JSON.stringify({ proposal_id: proposalId }) });
