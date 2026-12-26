/**
 * How, when and where a report photo was taken (docs/api-changes.md section 29).
 * Recorded by the app, not proof. Only the stamp text is shown over the photo: the photo
 * that is uploaded (and read by photo AI) is never drawn on.
 */
import { isUsable, type Fix } from "./location";

export interface PhotoCapture {
  source: "in_app" | "upload";
  /** ISO 8601 with the phone's UTC offset, taken when the camera returned the photo. */
  capturedAt?: string;
  latitude?: number;
  longitude?: number;
  accuracyM?: number;
}

const pad = (n: number) => String(Math.trunc(Math.abs(n))).padStart(2, "0");

/** A time with this phone's UTC offset, e.g. 2026-12-26T11:42:10+05:45 (the server refuses a time without one). */
export function isoWithOffset(date: Date): string {
  const offset = -date.getTimezoneOffset();
  const sign = offset >= 0 ? "+" : "-";
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}${sign}${pad(offset / 60)}:${pad(offset % 60)}`;
}

/** The details of a photo just taken with the app's camera; the position only if the fix is usable. */
export function inAppCapture(at: Date, fix: Fix | undefined): PhotoCapture {
  const capture: PhotoCapture = { source: "in_app", capturedAt: isoWithOffset(at) };
  if (fix && isUsable(fix.latitude, fix.longitude)) {
    capture.latitude = fix.latitude;
    capture.longitude = fix.longitude;
    if (fix.accuracyM != null && Number.isFinite(fix.accuracyM) && fix.accuracyM > 0 && fix.accuracyM <= 100_000)
      capture.accuracyM = fix.accuracyM;
  }
  return capture;
}

/** The `media_capture` entry for POST /observations. A gallery photo is an upload with nothing recorded. */
export function mediaCaptureEntry(mediaAssetId: string, capture: PhotoCapture | undefined) {
  if (!capture || capture.source !== "in_app") return { media_asset_id: mediaAssetId, source: "upload" as const };
  return {
    media_asset_id: mediaAssetId,
    source: "in_app" as const,
    ...(capture.capturedAt ? { captured_at: capture.capturedAt } : {}),
    ...(capture.latitude != null && capture.longitude != null
      ? { latitude: capture.latitude, longitude: capture.longitude, ...(capture.accuracyM != null ? { accuracy_m: capture.accuracyM } : {}) }
      : {}),
  };
}

const NE_DIGITS = "०१२३४५६७८९";
const neDigits = (text: string) => text.replace(/[0-9]/g, (d) => NE_DIGITS[Number(d)] ?? d);

/** The stamp shown over the photo: Kathmandu date and time, coordinates with accuracy (or "Location not recorded"). */
export function stampLines(capture: PhotoCapture, locale: "en" | "ne"): string[] {
  const lines: string[] = [];
  if (capture.capturedAt) {
    const text = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kathmandu", day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false }).format(new Date(capture.capturedAt));
    lines.push(locale === "ne" ? `${neDigits(text)} (काठमाडौं)` : `${text} (Kathmandu)`);
  }
  if (capture.latitude != null && capture.longitude != null) {
    const acc = capture.accuracyM != null ? ` ±${Math.round(capture.accuracyM)} ${locale === "ne" ? "मि." : "m"}` : "";
    const text = `${capture.latitude.toFixed(5)}, ${capture.longitude.toFixed(5)}${acc}`;
    lines.push(locale === "ne" ? neDigits(text) : text);
  } else lines.push(locale === "ne" ? "स्थान रेकर्ड भएन" : "Location not recorded");
  return lines;
}
