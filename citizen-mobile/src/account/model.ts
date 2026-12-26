/** Pure rules for the account screens: saved places, settings, deleting, planned trips, the service area. */
import serviceArea from "./service-area.json";

export type PlaceKind = "HOME" | "WORK" | "OTHER";
export interface SavedPlace {
  id: string;
  name: string;
  kind: PlaceKind;
  lat: number;
  lon: number;
  address?: string | null;
}

export interface NotificationSettings {
  language: "en" | "ne";
  push_enabled: boolean;
  alerts: { road_reports: boolean; official: boolean; rain: boolean; report_updates: boolean };
  quiet_hours: { start: string; end: string; allow_official: boolean } | null;
  timezone: string;
}

/** The exact words a person must type before the account is erased. */
export const DELETE_PHRASE = "DELETE MY ACCOUNT";
export const deleteReady = (password: string, typed: string) => password.length > 0 && typed === DELETE_PHRASE;

/** True when the point is inside the ring (x = lon, y = lat), by the usual ray count. */
export function inRing(lon: number, lat: number, ring: readonly (readonly number[])[]): boolean {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi = 0, yi = 0] = ring[i] ?? [];
    const [xj = 0, yj = 0] = ring[j] ?? [];
    if (yi > lat !== yj > lat && lon < ((xj - xi) * (lat - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

/**
 * Whether a point is outside the 18 municipalities Civix serves. The outline comes from the same
 * boundary files the server loads (frontend/scripts/build-service-area.py), widened by about 100 m
 * so the warning never fires for a point the server would accept. A hint only: the server decides.
 */
export const outsideServiceArea = (lat: number, lon: number): boolean =>
  !serviceArea.rings.some((ring) => inRing(lon, lat, ring));

/** "HH:MM" as typed, or null when it is not a time of day. */
export const cleanTime = (text: string): string | null => {
  const match = /^(\d{1,2}):(\d{2})$/.exec(text.trim());
  if (!match) return null;
  const [h, m] = [Number(match[1]), Number(match[2])];
  return h < 24 && m < 60 ? `${String(h).padStart(2, "0")}:${match[2]}` : null;
};

/** Monday is 0, as the server counts days. */
export const WEEKDAYS = [0, 1, 2, 3, 4, 5, 6] as const;
export const toggleDay = (days: number[], day: number): number[] =>
  (days.includes(day) ? days.filter((d) => d !== day) : [...days, day]).sort((a, b) => a - b);

export interface PlannedTripPlan {
  origin: { lat: number; lon: number };
  destination: { lat: number; lon: number };
  vehicle: string;
  mode: "FASTEST" | "SAFEST";
  departs_at: string;
  days: number[];
}
export const plannedTripBody = (name: string, plan: PlannedTripPlan) => ({ kind: "PLANNED" as const, name: name.slice(0, 80), plan });

export const quietHoursOn = (): NonNullable<NotificationSettings["quiet_hours"]> => ({ start: "22:00", end: "07:00", allow_official: true });
