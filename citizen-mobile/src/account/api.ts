/** Saved places, notification settings, deleting the account, help and about, and planned trips. */
import { apiRequest } from "../api/http";
import { DELETE_PHRASE, plannedTripBody, type NotificationSettings, type PlannedTripPlan, type PlaceKind, type SavedPlace } from "./model";

export const listPlaces = (): Promise<SavedPlace[]> => apiRequest("/me/places");
export const addPlace = (body: { name: string; kind: PlaceKind; lat: number; lon: number; address?: string }): Promise<SavedPlace> =>
  apiRequest("/me/places", { method: "POST", body: JSON.stringify(body) });
export const removePlace = (id: string): Promise<void> => apiRequest(`/me/places/${encodeURIComponent(id)}`, { method: "DELETE" });

export const getSettings = (): Promise<NotificationSettings> => apiRequest("/me/notification-settings");
export const putSettings = (settings: NotificationSettings): Promise<NotificationSettings> =>
  apiRequest("/me/notification-settings", { method: "PUT", body: JSON.stringify(settings) });

export const deleteAccount = (password: string): Promise<{ erased: boolean }> =>
  apiRequest("/me", { method: "DELETE", body: JSON.stringify({ password, confirm: DELETE_PHRASE }) });

export interface ContentSection { id: string; heading: string; body: string }
export interface ContentPage { en: { title: string; sections: ContentSection[] }; ne: { title: string; sections: ContentSection[] } }
export const getContent = (key: "help" | "about"): Promise<ContentPage> => apiRequest(`/content/${key}`, { auth: false });

export const followPlannedTrip = (name: string, plan: PlannedTripPlan): Promise<{ id: string }> =>
  apiRequest("/alerts/subscriptions", { method: "POST", body: JSON.stringify(plannedTripBody(name, plan)) });
