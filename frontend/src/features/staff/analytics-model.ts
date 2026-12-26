import type { Incident } from "@/types";

const CLOSED = new Set(["RESOLVED", "DISMISSED", "CLOSED"]);
const DAY = 86_400_000;
const dayKey = (ms: number) => new Date(ms).toLocaleDateString("en-CA", { timeZone: "Asia/Kathmandu" });

export interface Analytics {
  total: number;
  open: number;
  newInWeek: number;
  resolvedInWeek: number;
  openUnassigned: number;
  /** Median hours from first detection to the last update of resolved incidents; null with fewer than 3. */
  medianResolveHours: number | null;
  perDay: Array<{ day: string; count: number }>;
  byStatus: Array<[string, number]>;
  byCategory: Array<[string, number]>;
  bySeverity: Array<[string, number]>;
}

const tally = (values: string[]): Array<[string, number]> => {
  const counts = new Map<string, number>();
  for (const v of values) counts.set(v, (counts.get(v) ?? 0) + 1);
  return [...counts.entries()].sort((a, b) => b[1] - a[1]);
};

export function analyse(incidents: Incident[], now: number, days = 14): Analytics {
  const open = incidents.filter((i) => !CLOSED.has(i.status));
  const week = now - 7 * DAY;
  const resolved = incidents.filter((i) => i.status === "RESOLVED");
  const hours = resolved.map((i) => (Date.parse(i.updatedAt) - Date.parse(i.firstDetected)) / 3_600_000).filter((h) => h >= 0).sort((a, b) => a - b);
  const perDayMap = new Map<string, number>();
  for (const i of incidents) { const k = dayKey(Date.parse(i.firstDetected)); perDayMap.set(k, (perDayMap.get(k) ?? 0) + 1); }
  const perDay = Array.from({ length: days }, (_, n) => { const day = dayKey(now - (days - 1 - n) * DAY); return { day, count: perDayMap.get(day) ?? 0 }; });
  return {
    total: incidents.length,
    open: open.length,
    newInWeek: incidents.filter((i) => Date.parse(i.firstDetected) >= week).length,
    resolvedInWeek: resolved.filter((i) => Date.parse(i.updatedAt) >= week).length,
    openUnassigned: open.filter((i) => !i.assignment && !i.assignedAuthority).length,
    medianResolveHours: hours.length >= 3 ? hours[Math.floor(hours.length / 2)] : null,
    perDay,
    byStatus: tally(incidents.map((i) => i.status)),
    byCategory: tally(incidents.map((i) => i.category)),
    bySeverity: tally(incidents.map((i) => i.severity)),
  };
}
