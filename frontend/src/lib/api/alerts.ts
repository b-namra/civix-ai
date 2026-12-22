import type { Account, AlertList, FollowedArea, UserAlert } from "@/types/alerts";
import type { LoginResult } from "@/types/road-updates";
import { API_URL, apiRequest } from "./http";
import { officialToken } from "./road-updates";

/** Everything here is for a signed-in person: the one login, as a bearer token. */
function authed<T>(path: string, init?: RequestInit): Promise<T> {
  const token = officialToken.get();
  return apiRequest<T>(path, { ...init, headers: { ...(token ? { Authorization: `Bearer ${token}` } : {}), ...init?.headers } });
}

export async function signIn(username: string, password: string): Promise<void> {
  const result = await apiRequest<LoginResult>("/auth/login", { method: "POST", body: JSON.stringify({ username: username.trim(), password }) });
  officialToken.set(result.token);
}

/** Sign-up always makes a citizen account; the request has no role field. */
export async function signUp(input: { username: string; password: string; municipalityCode?: string }): Promise<void> {
  const body: Record<string, string> = { username: input.username.trim(), password: input.password };
  if (input.municipalityCode?.trim()) body.municipality_code = input.municipalityCode.trim();
  const result = await apiRequest<LoginResult>("/auth/register", { method: "POST", body: JSON.stringify(body) });
  officialToken.set(result.token);
}

export async function signOut(): Promise<void> {
  try { await authed<void>("/auth/logout", { method: "POST" }); } finally { officialToken.clear(); }
}

export const whoAmI = (): Promise<Account> => authed("/auth/me");
export const listAlerts = (): Promise<AlertList> => authed("/alerts");
export const markAlertRead = (id: string): Promise<UserAlert> => authed(`/alerts/${id}/read`, { method: "POST" });
export const markAllAlertsRead = (): Promise<{ marked: number }> => authed("/alerts/read-all", { method: "POST" });
export const listFollowedAreas = (): Promise<FollowedArea[]> => authed("/alerts/subscriptions");
export const followArea = (area: { name: string; latitude: number; longitude: number; radius_m: number }): Promise<FollowedArea> =>
  authed("/alerts/subscriptions", { method: "POST", body: JSON.stringify({ kind: "AREA", ...area }) });
export const unfollowArea = (id: string): Promise<void> => authed(`/alerts/subscriptions/${id}`, { method: "DELETE" });

/** The live stream of this person's alerts. Needs fetch, not EventSource: it sends the token. */
export function openAlertStream(signal: AbortSignal): Promise<Response> {
  const token = officialToken.get();
  return fetch(`${API_URL}/alerts/events`, { headers: { Accept: "text/event-stream", ...(token ? { Authorization: `Bearer ${token}` } : {}) }, signal });
}
