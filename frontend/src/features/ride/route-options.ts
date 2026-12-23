import type { PublicRoadUpdate } from "@/types/road-updates";
import type { LiveRoute } from "@/types/routing";
import { cumulative, project, type LonLat } from "./geo";

const ids = (r: LiveRoute) => r.road_segments.map((s) => s.physical_segment_id).join(",");

/** Two plans are the same route when they use the same stretches in the same order. */
export function sameRoute(a: LiveRoute, b: LiveRoute): boolean {
  if (a.road_segments.length && b.road_segments.length) return ids(a) === ids(b);
  return Math.abs(a.distance_m - b.distance_m) < 15 && Math.abs(a.duration_seconds - b.duration_seconds) < 15;
}

export interface SaferReason { summary: string; details: string[] }

/**
 * Why the safer route is safer, using only what the server said. The server's
 * safer plan avoids roads with verified condition reports and flood risk; we
 * name the roads it skips and repeat its own notes, and invent nothing else.
 */
export function saferReason(safer: LiveRoute, fastest: LiveRoute): SaferReason {
  const kept = new Set(safer.road_segments.map((s) => s.physical_segment_id));
  const skipped = [...new Set(fastest.road_segments.filter((s) => !kept.has(s.physical_segment_id) && s.name).map((s) => s.name))].slice(0, 3);
  const notes = (safer.explanation ?? []).filter((e) => e.type !== "OPTIMIZATION_MODE").map((e) => e.message);
  const fastNotes = (fastest.explanation ?? []).filter((e) => e.type !== "OPTIMIZATION_MODE").map((e) => e.message);
  const summary = skipped.length ? `Avoids ${skipped.join(", ")}, where there are verified condition reports or flood risk.` : "Avoids roads with verified condition reports or flood risk.";
  return { summary, details: [...fastNotes.map((n) => `Fastest route: ${n}`), ...notes] };
}

export interface ClosureOnRoute { id: string; road: string; kind: PublicRoadUpdate["kind"]; cause: PublicRoadUpdate["cause"]; status: PublicRoadUpdate["status"]; expected_end_at: string | null; starts_at: string }

/** Road updates whose line runs along the route: a few points of the update lie within `within` metres of it. */
export function closuresOnRoute(route: LiveRoute, updates: PublicRoadUpdate[], within = 25): ClosureOnRoute[] {
  const line = route.geometry.coordinates.map((c) => [c[0], c[1]] as LonLat);
  if (line.length < 2) return [];
  const cum = cumulative(line);
  return updates.filter((u) => {
    const points = u.geometry.coordinates.flat();
    const near = points.filter((p) => project(line, cum, [p[0], p[1]]).offset <= within).length;
    return near >= Math.min(2, points.length);
  }).map((u) => ({ id: u.id, road: u.road_names.join(", ") || "Unnamed road", kind: u.kind, cause: u.cause, status: u.status, expected_end_at: u.expected_end_at, starts_at: u.starts_at }));
}

/** Where to draw a closure's icon: the middle point of its longest line. */
export function closureIconPoint(update: PublicRoadUpdate): [number, number] | null {
  const longest = [...update.geometry.coordinates].sort((a, b) => b.length - a.length)[0];
  if (!longest?.length) return null;
  const p = longest[Math.floor(longest.length / 2)];
  return [p[0], p[1]];
}

export const formatMin = (s: number) => (s >= 3600 ? `${Math.floor(s / 3600)} h ${Math.round((s % 3600) / 60)} min` : `${Math.max(1, Math.round(s / 60))} min`);
export const formatKm = (m: number) => (m < 1000 ? `${Math.round(m / 10) * 10} m` : `${(m / 1000).toFixed(1)} km`);

/** Does the route pass within `within` metres of a point? Used to steer around a reported problem. */
export function routePassesNear(route: LiveRoute, at: { lat: number; lon: number }, within = 60): boolean {
  const line = route.geometry.coordinates.map((c) => [c[0], c[1]] as LonLat);
  if (line.length < 2) return false;
  return project(line, cumulative(line), [at.lon, at.lat]).offset <= within;
}
