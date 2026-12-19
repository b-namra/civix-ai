"use client";

import { useCallback, useSyncExternalStore } from "react";
import type { Stop } from "@/types/places";

/** Recent places stay on this device only, in localStorage. Nothing is sent to the server. */
export const RECENT_KEY = "civix.recent-places.v1";
const MAX = 8;
const listeners = new Set<() => void>();
let cache: { raw: string | null; value: Stop[] } = { raw: null, value: [] };

function read(): Stop[] {
  if (typeof window === "undefined") return [];
  const raw = window.localStorage.getItem(RECENT_KEY);
  if (raw === cache.raw) return cache.value;
  let value: Stop[] = [];
  try { value = raw ? (JSON.parse(raw) as Stop[]).filter((s) => typeof s?.lat === "number" && typeof s?.lon === "number") : []; } catch { value = []; }
  cache = { raw, value };
  return value;
}

function write(next: Stop[]) {
  window.localStorage.setItem(RECENT_KEY, JSON.stringify(next.slice(0, MAX)));
  listeners.forEach((l) => l());
}

const subscribe = (listener: () => void) => { listeners.add(listener); return () => { listeners.delete(listener); }; };
const empty: Stop[] = [];

export function useRecentPlaces() {
  const recent = useSyncExternalStore(subscribe, read, () => empty);
  const remember = useCallback((stop: Stop) => {
    if (stop.source === "gps") return;
    const same = (s: Stop) => s.name === stop.name && Math.abs(s.lat - stop.lat) < 1e-4 && Math.abs(s.lon - stop.lon) < 1e-4;
    write([{ ...stop, source: "recent" }, ...read().filter((s) => !same(s))]);
  }, []);
  const clear = useCallback(() => write([]), []);
  return { recent, remember, clear };
}
