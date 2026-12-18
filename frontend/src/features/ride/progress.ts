import { cumulative, project, type LonLat } from "./geo";
import type { Maneuver } from "./turns";

/** Further than this from the route line counts as off the route. */
export const OFF_ROUTE_M = 50;

export interface Progress {
  along: number;
  remainingM: number;
  remainingS: number;
  offRouteM: number;
  offRoute: boolean;
  next: Maneuver | null;
  toNextM: number;
  snapped: LonLat;
}

/**
 * Where the traveller is on the route. Remaining time is the route's estimate
 * scaled by the distance still to go; it is not live traffic.
 */
export function routeProgress(coordinates: number[][], durationS: number, steps: Maneuver[], position: LonLat): Progress {
  const line = coordinates.map((c) => [c[0], c[1]] as LonLat);
  const cum = cumulative(line);
  const total = cum[cum.length - 1] || 1;
  const { along, offset, index } = project(line, cum, position);
  const next = steps.find((s) => s.at > along + 5) ?? null;
  const t = (along - cum[index]) / ((cum[index + 1] ?? cum[index]) - cum[index] || 1);
  const a = line[index], b = line[index + 1] ?? line[index];
  const remainingM = Math.max(0, total - along);
  return {
    along,
    remainingM,
    remainingS: durationS * (remainingM / total),
    offRouteM: offset,
    offRoute: offset > OFF_ROUTE_M,
    next,
    toNextM: next ? Math.max(0, next.at - along) : 0,
    snapped: [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t],
  };
}
