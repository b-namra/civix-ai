/** Small pure helpers for the route screen. */
import { cumulative, project, type LonLat } from "./geo";
import type { LatLon, LiveRoute, RouteSegment, Stop, Vehicle } from "./api";

export const VEHICLES: Vehicle[] = ["CAR", "MOTORCYCLE", "FOOT"];

/** Minutes after now for each departure choice; 0 means leave now. */
export const DEPARTURE_CHOICES = [0, 15, 30, 60, 120] as const;
export type DepartureChoice = (typeof DEPARTURE_CHOICES)[number];

/** The ISO time to send for a choice, or undefined for "now". */
export function departureIso(choice: DepartureChoice, now: Date = new Date()): string | undefined {
  return choice === 0 ? undefined : new Date(now.getTime() + choice * 60_000).toISOString();
}

export const formatMin = (seconds: number) =>
  seconds >= 3600
    ? `${Math.floor(seconds / 3600)} h ${Math.round((seconds % 3600) / 60)} min`
    : `${Math.max(1, Math.round(seconds / 60))} min`;
export const formatKm = (metres: number) =>
  metres < 1000 ? `${Math.round(metres / 10) * 10} m` : `${(metres / 1000).toFixed(1)} km`;
export const formatClock = (iso: string | null | undefined) =>
  iso ? new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "—";

/** The ETA: the server's arrive time when it sent one, else departure plus the duration. */
export function arrivalOf(route: LiveRoute, now: Date = new Date()): string {
  if (route.arrive_at) return route.arrive_at;
  const start = route.depart_at ? new Date(route.depart_at) : now;
  return new Date(start.getTime() + route.duration_seconds * 1000).toISOString();
}

export const gpsStop = (at: LatLon, name: string): Stop => ({ name, lat: at.lat, lon: at.lon, source: "gps" });

/** Names of the roads along the route, in order, without repeats. */
export function roadsAlong(route: LiveRoute): string[] {
  const names: string[] = [];
  for (const segment of route.road_segments) {
    const name = segment.name?.trim();
    if (name && names[names.length - 1] !== name) names.push(name);
  }
  return names;
}

/**
 * Which road segment of the route is at a tapped point. Segments follow each other along
 * the line, so the tap's distance along the line is matched against their lengths.
 * Returns null when the tap is far from the line.
 */
export function segmentAtTap(coordinates: number[][], segments: RouteSegment[], tap: LonLat, maxOffsetM = 60): RouteSegment | null {
  if (coordinates.length < 2 || segments.length === 0) return null;
  const line = coordinates.map((c) => [c[0], c[1]] as LonLat);
  const cum = cumulative(line);
  const hit = project(line, cum, tap);
  if (hit.offset > maxOffsetM) return null;
  const total = cum[cum.length - 1] || 1;
  const declared = segments.reduce((sum, s) => sum + s.length_m, 0) || 1;
  const target = (hit.along / total) * declared;
  let end = 0;
  for (const segment of segments) {
    end += segment.length_m;
    if (target <= end) return segment;
  }
  return segments[segments.length - 1] ?? null;
}

/** [west, south, east, north] of the points, or null when there are none. */
export function boundsOfPoints(points: number[][]): [number, number, number, number] | null {
  if (points.length === 0) return null;
  let w = Infinity, s = Infinity, e = -Infinity, n = -Infinity;
  for (const p of points) {
    const lon = p[0]!, lat = p[1]!;
    w = Math.min(w, lon); e = Math.max(e, lon); s = Math.min(s, lat); n = Math.max(n, lat);
  }
  return [w, s, e, n];
}

/** The colour a road status gets, matching the legend on the map. */
export const STATUS_COLOUR = {
  CLOSED: "#d92d3a",
  LIKELY_BLOCKED: "#e8590c",
  CAUTION: "#d19a00",
  OPEN: "#2f9e44",
  UNKNOWN: "#7a8a90",
} as const;

export interface FlaggedRoad {
  stretchId: string;
  name: string;
  status: "CLOSED" | "LIKELY_BLOCKED" | "CAUTION" | "RESTRICTED" | "FLOOD_PRONE";
}
/**
 * The roads on the route that the city overview marks as not OK, in route order.
 * The overview names stretches by `road_stretch_id`, the same ids the route's segments carry.
 */
export function flaggedAlong(
  route: LiveRoute,
  notOk: { properties: { road_stretch_id: string; status: FlaggedRoad["status"]; name: string | null } }[],
): FlaggedRoad[] {
  const byId = new Map(notOk.map((f) => [f.properties.road_stretch_id, f.properties]));
  const seen = new Set<string>();
  const out: FlaggedRoad[] = [];
  for (const segment of route.road_segments) {
    const hit = byId.get(segment.physical_segment_id);
    if (!hit || seen.has(segment.physical_segment_id)) continue;
    seen.add(segment.physical_segment_id);
    out.push({ stretchId: segment.physical_segment_id, name: hit.name ?? segment.name ?? "", status: hit.status });
  }
  return out;
}

/** Does the route pass within `within` metres of a point? Used to steer around a reported problem. */
export function routePassesNear(route: LiveRoute, at: LatLon, within = 60): boolean {
  const line = route.geometry.coordinates.map((c) => [c[0], c[1]] as LonLat);
  if (line.length < 2) return false;
  return project(line, cumulative(line), [at.lon, at.lat]).offset <= within;
}
