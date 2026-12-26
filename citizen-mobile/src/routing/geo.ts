/** Small geometry helpers on [lon, lat] points. Distances in metres. */

export type LonLat = [number, number];
const R = 6_371_000;
const rad = (d: number) => (d * Math.PI) / 180;

export function haversine(a: LonLat, b: LonLat): number {
  const dLat = rad(b[1] - a[1]);
  const dLon = rad(b[0] - a[0]);
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(rad(a[1])) * Math.cos(rad(b[1])) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.min(1, Math.sqrt(h)));
}

/** Distance from the start of the line to each of its points. */
export function cumulative(line: LonLat[]): number[] {
  const out = [0];
  for (let i = 1; i < line.length; i++) out.push(out[i - 1]! + haversine(line[i - 1]!, line[i]!));
  return out;
}

/** Where a point falls on the line: distance along it and how far off it is. */
export function project(line: LonLat[], cum: number[], p: LonLat): { along: number; offset: number; index: number } {
  const kx = Math.cos(rad(p[1])) * (Math.PI / 180) * R;
  const ky = (Math.PI / 180) * R;
  let best = { along: 0, offset: Infinity, index: 0 };
  for (let i = 1; i < line.length; i++) {
    const a = line[i - 1]!, b = line[i]!;
    const ax = (a[0] - p[0]) * kx, ay = (a[1] - p[1]) * ky;
    const bx = (b[0] - p[0]) * kx, by = (b[1] - p[1]) * ky;
    const dx = bx - ax, dy = by - ay;
    const len2 = dx * dx + dy * dy;
    const t = len2 ? Math.max(0, Math.min(1, -(ax * dx + ay * dy) / len2)) : 0;
    const offset = Math.hypot(ax + dx * t, ay + dy * t);
    if (offset < best.offset) best = { along: cum[i - 1]! + (cum[i]! - cum[i - 1]!) * t, offset, index: i - 1 };
  }
  return best;
}
