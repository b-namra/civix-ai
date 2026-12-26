/**
 * The phone's real GPS position, or a clear reason why there is none.
 * There is no fallback coordinate: a report without a real fix is not sent.
 */
export interface Fix {
  latitude: number;
  longitude: number;
  accuracyM: number | null;
  timestamp: number;
}

export type FixResult =
  | { ok: true; fix: Fix }
  | { ok: false; reason: "denied" | "services_off" | "timeout" | "unavailable" };

export interface LocationApi {
  requestPermission(): Promise<"granted" | "denied">;
  servicesEnabled(): Promise<boolean>;
  currentPosition(): Promise<{
    latitude: number;
    longitude: number;
    accuracy: number | null;
    timestamp: number;
  }>;
}

/** Above this the position is too rough to place a pothole; the citizen is warned. */
export const LOW_ACCURACY_M = 100;

export async function getDeviceFix(api: LocationApi, timeoutMs = 20_000): Promise<FixResult> {
  if ((await api.requestPermission()) !== "granted") return { ok: false, reason: "denied" };
  if (!(await api.servicesEnabled())) return { ok: false, reason: "services_off" };
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    const position = await Promise.race([
      api.currentPosition(),
      new Promise<"timeout">((resolve) => {
        timer = setTimeout(() => resolve("timeout"), timeoutMs);
      }),
    ]);
    if (position === "timeout") return { ok: false, reason: "timeout" };
    if (!isUsable(position.latitude, position.longitude)) return { ok: false, reason: "unavailable" };
    return {
      ok: true,
      fix: {
        latitude: position.latitude,
        longitude: position.longitude,
        accuracyM: position.accuracy,
        timestamp: position.timestamp,
      },
    };
  } catch {
    return { ok: false, reason: "unavailable" };
  } finally {
    if (timer) clearTimeout(timer);
  }
}

/** Reject values a broken GPS reports: NaN, out of range, or exactly 0,0 ("null island"). */
export function isUsable(latitude: number, longitude: number): boolean {
  return (
    Number.isFinite(latitude) &&
    Number.isFinite(longitude) &&
    Math.abs(latitude) <= 90 &&
    Math.abs(longitude) <= 180 &&
    !(latitude === 0 && longitude === 0)
  );
}

export const isLowAccuracy = (fix: Fix): boolean => fix.accuracyM === null || fix.accuracyM > LOW_ACCURACY_M;
