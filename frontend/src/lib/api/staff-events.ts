import { useSyncExternalStore } from "react";
import { API_URL } from "./http";
import { officialToken } from "./road-updates";

/**
 * GET /staff/events is a Server-Sent Events stream of incident and closure changes. While it is
 * connected the staff screens refresh from its events and stop polling; if it drops they fall
 * back to polling until it is back. The state is shared by every screen.
 */
export type StreamState = "off" | "live" | "reconnecting";
let state: StreamState = "off";
const listeners = new Set<() => void>();
export const setStreamState = (next: StreamState) => { if (state !== next) { state = next; listeners.forEach((l) => l()); } };
export const useStreamState = (): StreamState => useSyncExternalStore((l) => { listeners.add(l); return () => { listeners.delete(l); }; }, () => state, () => "off");
/** Poll every `ms` only while the live stream is not connected. */
export const pollUnlessLive = (live: StreamState, ms = 15_000): number | false => (live === "live" ? false : ms);

export function openStaffEvents(signal: AbortSignal, lastEventId?: string): Promise<Response> {
  const token = officialToken.get();
  return fetch(`${API_URL}/staff/events`, { headers: { Accept: "text/event-stream", ...(token ? { Authorization: `Bearer ${token}` } : {}), ...(lastEventId ? { "Last-Event-ID": lastEventId } : {}) }, signal });
}

/** What a stream event means for the cached screens: which query keys to reload. */
export const keysForEvent = (event: string): string[][] =>
  event.startsWith("closure.") ? [["official-road-updates"], ["public-road-updates"], ["official-clearances"]]
  : event.startsWith("incident.") ? [["civix"], ["duplicates"], ["inspector-photos"], ["official-area-alerts"]]
  : event === "ready" ? [["civix"], ["official-road-updates"]]
  : [];
