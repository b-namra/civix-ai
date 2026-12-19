/** Small geometry helpers on [lon, lat] coordinates. Distances in metres. */

export type LonLat = [number, number];
const R = 6_371_000;
const rad = (d: number) => (d * Math.PI) / 180;
const deg = (r: number) => (r * 180) / Math.PI;

export function haversine(a: LonLat, b: LonLat): number {
  const dLat = rad(b[1] - a[1]);
  const dLon = rad(b[0] - a[0]);
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(rad(a[1])) * Math.cos(rad(b[1])) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.min(1, Math.sqrt(h)));
}

/** Compass bearing from a to b, 0 = north, 90 = east. */
export function bearing(a: LonLat, b: LonLat): number {
  const y = Math.sin(rad(b[0] - a[0])) * Math.cos(rad(b[1]));
  const x = Math.cos(rad(a[1])) * Math.sin(rad(b[1])) - Math.sin(rad(a[1])) * Math.cos(rad(b[1])) * Math.cos(rad(b[0] - a[0]));
  return (deg(Math.atan2(y, x)) + 360) % 360;
}

/** Signed difference to - from in (-180, 180]; positive means turning right. */
export function turnAngle(from: number, to: number): number {
  let d = (to - from) % 360;
  if (d > 180) d -= 360;
  if (d <= -180) d += 360;
  return d;
}

export function cumulative(line: LonLat[]): number[] {
  const out = [0];
  for (let i = 1; i < line.length; i++) out.push(out[i - 1] + haversine(line[i - 1], line[i]));
  return out;
}

/** The point at a distance along the line. */
export function pointAt(line: LonLat[], cum: number[], distance: number): LonLat {
  if (distance <= 0) return line[0];
  const total = cum[cum.length - 1];
  if (distance >= total) return line[line.length - 1];
  let i = 1;
  while (i < cum.length && cum[i] < distance) i++;
  const span = cum[i] - cum[i - 1] || 1;
  const t = (distance - cum[i - 1]) / span;
  return [line[i - 1][0] + (line[i][0] - line[i - 1][0]) * t, line[i - 1][1] + (line[i][1] - line[i - 1][1]) * t];
}

/** Where a point falls on the line: distance along it and how far off it is. */
export function project(line: LonLat[], cum: number[], p: LonLat): { along: number; offset: number; index: number } {
  const kx = Math.cos(rad(p[1])) * (Math.PI / 180) * R;
  const ky = (Math.PI / 180) * R;
  let best = { along: 0, offset: Infinity, index: 0 };
  for (let i = 1; i < line.length; i++) {
    const ax = (line[i - 1][0] - p[0]) * kx, ay = (line[i - 1][1] - p[1]) * ky;
    const bx = (line[i][0] - p[0]) * kx, by = (line[i][1] - p[1]) * ky;
    const dx = bx - ax, dy = by - ay;
    const len2 = dx * dx + dy * dy;
    const t = len2 ? Math.max(0, Math.min(1, -(ax * dx + ay * dy) / len2)) : 0;
    const cx = ax + dx * t, cy = ay + dy * t;
    const offset = Math.hypot(cx, cy);
    if (offset < best.offset) best = { along: cum[i - 1] + (cum[i] - cum[i - 1]) * t, offset, index: i - 1 };
  }
  return best;
}
