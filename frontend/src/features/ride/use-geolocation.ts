"use client";

import { useCallback, useEffect, useRef, useState } from "react";

export interface GpsFix { lat: number; lon: number; accuracy: number; heading: number | null; speed: number | null; at: number }
export type GpsStatus = "idle" | "locating" | "ok" | "denied" | "unavailable" | "unsupported";

export const GPS_MESSAGES: Record<Exclude<GpsStatus, "idle" | "locating" | "ok">, string> = {
  denied: "Location is blocked for this site. Allow it in your browser's site settings, or search for your start instead.",
  unavailable: "Your location can't be found right now. Search for your start or pick it on the map.",
  unsupported: "This browser can't share your location. Search for your start or pick it on the map.",
};

/**
 * The browser's GPS position. It starts by itself only if the site already has
 * permission; otherwise it waits for the traveller to tap "Use my location".
 */
export function useGeolocation() {
  const [fix, setFix] = useState<GpsFix | null>(null);
  const [status, setStatus] = useState<GpsStatus>("idle");
  const watch = useRef<number | null>(null);

  const start = useCallback(() => {
    if (typeof navigator === "undefined" || !navigator.geolocation) { setStatus("unsupported"); return; }
    if (watch.current !== null) return;
    setStatus((s) => (s === "ok" ? s : "locating"));
    watch.current = navigator.geolocation.watchPosition(
      (p) => {
        setFix({ lat: p.coords.latitude, lon: p.coords.longitude, accuracy: p.coords.accuracy, heading: Number.isFinite(p.coords.heading ?? NaN) ? p.coords.heading : null, speed: p.coords.speed, at: p.timestamp });
        setStatus("ok");
      },
      (error) => {
        setStatus(error.code === error.PERMISSION_DENIED ? "denied" : "unavailable");
        if (watch.current !== null) navigator.geolocation.clearWatch(watch.current);
        watch.current = null;
      },
      { enableHighAccuracy: true, maximumAge: 5_000, timeout: 20_000 },
    );
  }, []);

  useEffect(() => {
    let cancelled = false;
    const permissions = typeof navigator !== "undefined" ? navigator.permissions : undefined;
    permissions?.query({ name: "geolocation" as PermissionName }).then((result) => {
      if (!cancelled && result.state === "granted") start();
    }).catch(() => undefined);
    return () => {
      cancelled = true;
      if (watch.current !== null) navigator.geolocation?.clearWatch(watch.current);
      watch.current = null;
    };
  }, [start]);

  return { fix, status, start };
}
