import { apiRequest } from "./http";
import { officialToken } from "./road-updates";

function authed<T>(path: string, init?: RequestInit): Promise<T> {
  const token = officialToken.get();
  return apiRequest<T>(path, { ...init, headers: { ...(token ? { Authorization: `Bearer ${token}` } : {}), ...init?.headers } });
}

export type PlaceKind = "HOME" | "WORK" | "OTHER";
export interface SavedPlace { id: string; name: string; kind: PlaceKind; lat: number; lon: number; address?: string | null }
export const listSavedPlaces = (): Promise<SavedPlace[]> => authed("/me/places");
export const addSavedPlace = (body: { name: string; kind: PlaceKind; lat: number; lon: number; address?: string }): Promise<SavedPlace> =>
  authed("/me/places", { method: "POST", body: JSON.stringify(body) });
export const removeSavedPlace = (id: string): Promise<void> => authed(`/me/places/${encodeURIComponent(id)}`, { method: "DELETE" });

export interface NotificationSettings {
  language: "en" | "ne";
  push_enabled: boolean;
  alerts: { road_reports: boolean; official: boolean; rain: boolean; report_updates: boolean };
  quiet_hours: { start: string; end: string; allow_official: boolean } | null;
  timezone: string;
}
export const getNotificationSettings = (): Promise<NotificationSettings> => authed("/me/notification-settings");
export const saveNotificationSettings = (settings: NotificationSettings): Promise<NotificationSettings> =>
  authed("/me/notification-settings", { method: "PUT", body: JSON.stringify(settings) });

/** The exact words the person must type before the account is erased. */
export const DELETE_PHRASE = "DELETE MY ACCOUNT";
export const deleteMyAccount = (password: string): Promise<{ erased: boolean }> =>
  authed("/me", { method: "DELETE", body: JSON.stringify({ password, confirm: DELETE_PHRASE }) });

export interface ContentSection { id: string; heading: string; body: string }
export interface ContentPage { key: string; version: number; updated_at: string | null; en: { title: string; sections: ContentSection[] }; ne: { title: string; sections: ContentSection[] } }
export const getContentPage = (key: "help" | "about"): Promise<ContentPage> => apiRequest(`/content/${key}`);

/** The days a planned trip repeats on (the server's `days` field). */
export interface PlannedTripInput { name: string; origin: { lat: number; lon: number }; destination: { lat: number; lon: number }; vehicle?: string; mode?: string; departs_at: string; days: number[] }
export const followPlannedTrip = (input: PlannedTripInput) =>
  authed<{ id: string }>("/alerts/subscriptions", { method: "POST", body: JSON.stringify({ kind: "PLANNED", name: input.name, plan: { origin: input.origin, destination: input.destination, vehicle: input.vehicle, mode: input.mode, departs_at: input.departs_at, days: input.days } }) });
