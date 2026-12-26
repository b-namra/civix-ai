import type { Coordinate } from "@/types/routing";

export type LonLat = [number, number];
const R = 6371008.8;
const rad = Math.PI / 180;

/** Metres between two points (haversine). */
export function metresBetween(a: LonLat, b: LonLat): number {
  const dLat = (b[1] - a[1]) * rad, dLon = (b[0] - a[0]) * rad;
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(a[1] * rad) * Math.cos(b[1] * rad) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.min(1, Math.sqrt(h)));
}

export function lineLength(line: LonLat[]): number {
  let total = 0;
  for (let i = 1; i < line.length; i++) total += metresBetween(line[i - 1]!, line[i]!);
  return total;
}

/** The point `distance` metres along the line from its first point (clamped to the ends). */
export function pointAtDistance(line: LonLat[], distance: number): { point: LonLat; bearing: number; clamped: boolean } {
  let left = Math.max(0, distance);
  for (let i = 1; i < line.length; i++) {
    const a = line[i - 1]!, b = line[i]!;
    const step = metresBetween(a, b);
    if (left <= step || i === line.length - 1) {
      const t = step === 0 ? 0 : Math.min(1, left / step);
      return { point: [a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])], bearing: bearingBetween(a, b), clamped: left > step && i === line.length - 1 };
    }
    left -= step;
  }
  const only = line[0] ?? [0, 0];
  return { point: only, bearing: 0, clamped: true };
}

/** Compass bearing in degrees, 0 = north, clockwise. */
export function bearingBetween(a: LonLat, b: LonLat): number {
  const y = Math.sin((b[0] - a[0]) * rad) * Math.cos(b[1] * rad);
  const x = Math.cos(a[1] * rad) * Math.sin(b[1] * rad) - Math.sin(a[1] * rad) * Math.cos(b[1] * rad) * Math.cos((b[0] - a[0]) * rad);
  return (Math.atan2(y, x) / rad + 360) % 360;
}

export const toCoordinate = (p: LonLat): Coordinate => ({ lon: p[0], lat: p[1] });
export const toLonLat = (c: Coordinate): LonLat => [c.lon, c.lat];

export type Until = "2h" | "today" | "1d" | "1w" | "pick" | "reopened";
const KATHMANDU_OFFSET_MIN = 5 * 60 + 45;

/** When the closure should end, as an ISO time (null: until someone reopens it). */
export function untilIso(choice: Until, now: Date, picked: string): string | null {
  switch (choice) {
    case "2h": return new Date(now.getTime() + 2 * 3600_000).toISOString();
    case "1d": return new Date(now.getTime() + 24 * 3600_000).toISOString();
    case "1w": return new Date(now.getTime() + 7 * 24 * 3600_000).toISOString();
    case "today": { // 11:59 PM today, Kathmandu time
      const local = new Date(now.getTime() + KATHMANDU_OFFSET_MIN * 60_000);
      const end = Date.UTC(local.getUTCFullYear(), local.getUTCMonth(), local.getUTCDate(), 23, 59) - KATHMANDU_OFFSET_MIN * 60_000;
      return new Date(end).toISOString();
    }
    case "pick": return picked ? new Date(`${picked}:00+05:45`).toISOString() : null;
    default: return null;
  }
}

const dayName = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kathmandu", year: "numeric", month: "numeric", day: "numeric" });
const clock12 = new Intl.DateTimeFormat("en-US", { timeZone: "Asia/Kathmandu", hour: "numeric", minute: "2-digit", hour12: true });
const dateShort = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kathmandu", day: "numeric", month: "short" });

/** "6:00 PM today", "9:30 AM tomorrow", "6:00 PM on 3 Jan". */
export function whenWords(iso: string, now: Date): string {
  const at = new Date(iso);
  const time = clock12.format(at).replace(/\u202f/g, " ");
  const same = (d: Date) => dayName.format(d);
  if (same(at) === same(now)) return `${time} today`;
  if (same(at) === same(new Date(now.getTime() + 24 * 3600_000))) return `${time} tomorrow`;
  return `${time} on ${dateShort.format(at)}`;
}

export type Happening = "CLOSED" | "ONE_WAY" | "SLOW";
export interface SentenceInput { what: Happening; metres: number; road: string; towards?: string | null; untilIso: string | null; now: Date; lang: "en" | "ne" }

/** The one sentence staff confirm: "Close 64 m of Tripureshwar Marg until 6:00 PM today". */
export function confirmSentence(s: SentenceInput): string {
  const m = `${Math.round(s.metres)} m`;
  const until = s.untilIso ? whenWords(s.untilIso, s.now) : null;
  if (s.lang === "ne") {
    const tail = until ? ` ${until} सम्म` : " पुन: खोल्ने सम्म";
    if (s.what === "CLOSED") return `${s.road} को ${m} बन्द गर्ने${tail}`;
    if (s.what === "SLOW") return `${s.road} को ${m} मा सावधानी जनाउने${tail}`;
    return `${s.road} को ${m} एकतर्फी बनाउने${s.towards ? `, ${s.towards} तर्फ` : ""}${tail}`;
  }
  const tail = until ? ` until ${until}` : " until reopened";
  if (s.what === "CLOSED") return `Close ${m} of ${s.road}${tail}`;
  if (s.what === "SLOW") return `Mark ${m} of ${s.road} as slow, with caution${tail}`;
  return `Make ${m} of ${s.road} one-way${s.towards ? ` towards ${s.towards}` : ""}${tail}`;
}
