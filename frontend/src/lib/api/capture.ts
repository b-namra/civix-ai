/**
 * How, when and where a report photo was taken (docs/api-changes.md section 29).
 *
 * Recorded by the app, not proof: a phone's clock and location can be wrong. The stamp is
 * only ever drawn over the photo on screen (or onto a downloaded copy); the photo that is
 * uploaded, and that photo AI reads, is never changed by it.
 */
import type { Lang } from "@/lib/i18n";

export type CaptureSource = "in_app" | "upload";

/** What the app recorded when the shutter was pressed. */
export interface PhotoCapture {
  source: CaptureSource;
  /** ISO 8601 with the device's UTC offset, e.g. 2026-12-26T11:42:10+05:45. */
  capturedAt?: string;
  latitude?: number;
  longitude?: number;
  accuracyM?: number;
}

/** One entry of `media_capture` in POST /observations. */
export interface MediaCaptureEntry {
  media_asset_id: string;
  source: CaptureSource;
  captured_at?: string;
  latitude?: number;
  longitude?: number;
  accuracy_m?: number;
}

/** What the server sends back as `capture` on each photo. Times are UTC. */
export interface CaptureView {
  basis: "RECORDED_BY_APP";
  source: CaptureSource;
  captured_at: string | null;
  received_at: string | null;
  position: { latitude: number; longitude: number; accuracy_m: number | null } | null;
  heading?: number | null;
  road_name: string | null;
  ward: { code: string; name: string; name_ne?: string | null } | null;
  checks: { time_ok: boolean | null; time_check: "ok" | "sent_later" | "mismatch" | "unknown"; distance_m: number | null; far_from_pin: boolean };
}

const pad = (n: number) => String(Math.trunc(Math.abs(n))).padStart(2, "0");

/** A time as ISO 8601 with this device's UTC offset, which the server requires (never a bare local time). */
export function isoWithOffset(date: Date): string {
  const offset = -date.getTimezoneOffset();
  const sign = offset >= 0 ? "+" : "-";
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}${sign}${pad(offset / 60)}:${pad(offset % 60)}`;
}

/** A position the server will accept: real numbers in range, not exactly 0,0. */
export function usablePosition(lat: unknown, lon: unknown): boolean {
  return typeof lat === "number" && typeof lon === "number" && Number.isFinite(lat) && Number.isFinite(lon)
    && Math.abs(lat) <= 90 && Math.abs(lon) <= 180 && !(lat === 0 && lon === 0);
}

/** The entry to send for one photo. Values the server would refuse are left out rather than sent. */
export function mediaCaptureEntry(mediaAssetId: string, capture: PhotoCapture | undefined): MediaCaptureEntry {
  if (!capture || capture.source !== "in_app") return { media_asset_id: mediaAssetId, source: "upload" };
  const entry: MediaCaptureEntry = { media_asset_id: mediaAssetId, source: "in_app" };
  if (capture.capturedAt) entry.captured_at = capture.capturedAt;
  if (usablePosition(capture.latitude, capture.longitude)) {
    entry.latitude = capture.latitude;
    entry.longitude = capture.longitude;
    const a = capture.accuracyM;
    if (typeof a === "number" && Number.isFinite(a) && a > 0 && a <= 100_000) entry.accuracy_m = a;
  }
  return entry;
}

export interface Fix { latitude: number; longitude: number; accuracyM: number | null }

/**
 * A fresh GPS reading (never a cached one), or null when location is off, refused or slow.
 * The photo is never held back for it.
 */
export function freshFix(timeoutMs = 10_000, geo: Geolocation | undefined = typeof navigator !== "undefined" ? navigator.geolocation : undefined): Promise<Fix | null> {
  if (!geo) return Promise.resolve(null);
  return new Promise((resolve) => {
    let done = false;
    const finish = (fix: Fix | null) => { if (!done) { done = true; clearTimeout(timer); resolve(fix); } };
    const timer = setTimeout(() => finish(null), timeoutMs + 500);
    try {
      geo.getCurrentPosition(
        (p) => finish(usablePosition(p.coords.latitude, p.coords.longitude) ? { latitude: p.coords.latitude, longitude: p.coords.longitude, accuracyM: Number.isFinite(p.coords.accuracy) ? p.coords.accuracy : null } : null),
        () => finish(null),
        { enableHighAccuracy: true, maximumAge: 0, timeout: timeoutMs },
      );
    } catch { finish(null); }
  });
}

const WORDS = {
  takenInApp: { en: "Taken in app", ne: "एपबाट खिचिएको" },
  uploaded: { en: "Uploaded, time and place not confirmed", ne: "अपलोड गरिएको, समय र ठाउँ पुष्टि भएको छैन" },
  noLocation: { en: "Location not recorded", ne: "स्थान रेकर्ड भएन" },
  noTime: { en: "Time not recorded", ne: "समय रेकर्ड भएन" },
  accuracy: { en: "±{m} m", ne: "±{m} मि." },
  recorded: { en: "Recorded by the app, not verified", ne: "एपले रेकर्ड गरेको, प्रमाणित होइन" },
  far: { en: "Taken {m} m from the report pin", ne: "रिपोर्टको पिनबाट {m} मि. टाढा खिचिएको" },
  timeOff: { en: "The photo's time does not match when it was sent", ne: "फोटोको समय पठाएको समयसँग मेल खाँदैन" },
  sentLater: { en: "Sent later (kept offline)", ne: "पछि पठाइएको (अफलाइन राखिएको)" },
  download: { en: "Download stamped copy", ne: "छाप सहितको प्रति डाउनलोड" },
} as const;
export type CaptureWord = keyof typeof WORDS;
export const captureWord = (key: CaptureWord, lang: Lang, vars: Record<string, string | number> = {}) =>
  WORDS[key][lang].replace(/\{(\w+)\}/g, (_, k: string) => String(vars[k] ?? ""));

const NE_DIGITS = "०१२३४५६७८९";
const neDigits = (text: string) => text.replace(/[0-9]/g, (d) => NE_DIGITS[Number(d)] ?? d);

/** "26 Dec 2026, 11:42:10" in Kathmandu time (Nepali digits in Nepali). */
export function kathmanduTime(iso: string, lang: Lang): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const text = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kathmandu", day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false }).format(date);
  return lang === "ne" ? `${neDigits(text)} (काठमाडौं)` : `${text} (Kathmandu)`;
}

/** The lines drawn over a photo: date and time, coordinates with accuracy, road name. */
export interface StampInput { capturedAt?: string | null; latitude?: number | null; longitude?: number | null; accuracyM?: number | null; roadName?: string | null }
export function stampLines(s: StampInput, lang: Lang): string[] {
  const lines = [s.capturedAt ? kathmanduTime(s.capturedAt, lang) : captureWord("noTime", lang)];
  if (usablePosition(s.latitude, s.longitude)) {
    const coords = `${(s.latitude as number).toFixed(5)}, ${(s.longitude as number).toFixed(5)}`;
    const acc = s.accuracyM != null && Number.isFinite(s.accuracyM) ? ` ${captureWord("accuracy", lang, { m: Math.round(s.accuracyM) })}` : "";
    lines.push(lang === "ne" ? neDigits(coords + acc) : coords + acc);
  } else lines.push(captureWord("noLocation", lang));
  if (s.roadName) lines.push(s.roadName);
  return lines;
}

/** The stamp for a photo as the server describes it. */
export const stampFromView = (v: CaptureView): StampInput => ({
  capturedAt: v.captured_at, latitude: v.position?.latitude, longitude: v.position?.longitude, accuracyM: v.position?.accuracy_m, roadName: v.road_name,
});

/** Draw the photo with its stamp onto a canvas and return a JPEG. The uploaded original is untouched. */
export async function stampedCopy(imageUrl: string, lines: string[]): Promise<Blob> {
  const blob = await (await fetch(imageUrl)).blob();
  const bitmap = await createImageBitmap(blob, { imageOrientation: "from-image" });
  const canvas = document.createElement("canvas");
  canvas.width = bitmap.width; canvas.height = bitmap.height;
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("No canvas");
  ctx.drawImage(bitmap, 0, 0);
  const size = Math.max(14, Math.round(canvas.width / 45));
  const pad = Math.round(size * 0.6);
  const height = lines.length * size * 1.35 + pad * 2;
  ctx.fillStyle = "rgba(0,0,0,0.6)";
  ctx.fillRect(0, canvas.height - height, canvas.width, height);
  ctx.fillStyle = "#fff";
  ctx.font = `600 ${size}px system-ui, "Noto Sans Devanagari", sans-serif`;
  ctx.textBaseline = "top";
  lines.forEach((line, i) => ctx.fillText(line, pad, canvas.height - height + pad + i * size * 1.35));
  return new Promise((resolve, reject) => canvas.toBlob((b) => (b ? resolve(b) : reject(new Error("No image"))), "image/jpeg", 0.92));
}
