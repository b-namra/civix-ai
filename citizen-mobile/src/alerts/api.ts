/** The signed-in person's alerts and followed areas. Pure: fetch and token are passed in. */
import { errorFrom, type ApiRequest } from "../report/upload";

export interface Words {
  en: string;
  ne: string;
}

export interface MyAlert {
  id: string;
  title: Words;
  body: Words;
  created_at: string;
  read_at: string | null;
  /** An official area alert's state now; null for other alerts (docs/api-changes.md section 30). */
  area_alert?: { id: string; status: string; label: Words; in_force: boolean } | null;
}

/** False once an official alert has ended, been cancelled or run out. */
export const alertInForce = (alert: MyAlert): boolean => !alert.area_alert || alert.area_alert.in_force;

export interface FollowedArea {
  id: string;
  kind: "AREA" | "TRIP";
  name: string;
  created_at: string | null;
}

export function createAlertsApi(deps: {
  apiUrl: string;
  getToken: () => Promise<string | undefined>;
  fetchImpl?: typeof fetch;
}) {
  const call = deps.fetchImpl ?? ((...args: Parameters<typeof fetch>) => fetch(...args));
  const request: ApiRequest = async <T>(path: string, init: RequestInit = {}) => {
    const token = await deps.getToken();
    const response = await call(`${deps.apiUrl}${path}`, {
      ...init,
      headers: {
        Accept: "application/json",
        ...(init.body ? { "Content-Type": "application/json" } : {}),
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
    });
    if (!response.ok) throw await errorFrom(response);
    return (response.status === 204 ? undefined : await response.json()) as T;
  };
  return {
    list: () => request<{ unread: number; alerts: MyAlert[] }>("/alerts"),
    markRead: (id: string) => request<MyAlert>(`/alerts/${id}/read`, { method: "POST" }),
    markAllRead: () => request<{ marked: number }>("/alerts/read-all", { method: "POST" }),
    areas: () => request<FollowedArea[]>("/alerts/subscriptions"),
    follow: (area: { name: string; latitude: number; longitude: number; radius_m: number }) =>
      request<FollowedArea>("/alerts/subscriptions", {
        method: "POST",
        body: JSON.stringify({ kind: "AREA", ...area }),
      }),
    unfollow: (id: string) => request<void>(`/alerts/subscriptions/${id}`, { method: "DELETE" }),
  };
}
