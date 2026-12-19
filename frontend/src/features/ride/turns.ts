import { bearing, cumulative, pointAt, turnAngle, type LonLat } from "./geo";

export type ManeuverType = "depart" | "continue" | "slight" | "turn" | "sharp" | "uturn" | "arrive";
export type Side = "left" | "right" | null;

export interface Maneuver {
  type: ManeuverType;
  side: Side;
  /** The road you are on after this step, or null when OpenStreetMap has no name for it. */
  road: string | null;
  /** Distance from the start of the route to this step, in metres. */
  at: number;
  location: LonLat;
  text: string;
}

export interface RouteSegmentLike { name: string; length_m: number }

const COMPASS = ["north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west"];
const compass = (b: number) => COMPASS[Math.round(b / 45) % 8];
const roadName = (name: string | undefined | null) => (name && name.trim() ? name.trim() : null);
const onto = (road: string | null) => (road ? `onto ${road}` : "onto an unnamed road");

/** Bearing of the line just before or just after a distance, measured over about 20 m. */
function localBearing(line: LonLat[], cum: number[], at: number, after: boolean): number {
  const total = cum[cum.length - 1];
  const a = after ? at : Math.max(0, at - 20);
  const b = after ? Math.min(total, at + 20) : at;
  return bearing(pointAt(line, cum, a), pointAt(line, cum, b === a ? Math.min(total, a + 1) : b));
}

function classify(angle: number): { type: ManeuverType; side: Side } {
  const a = Math.abs(angle);
  const side: Side = angle > 0 ? "right" : "left";
  if (a < 20) return { type: "continue", side: null };
  if (a < 45) return { type: "slight", side };
  if (a < 135) return { type: "turn", side };
  if (a < 170) return { type: "sharp", side };
  return { type: "uturn", side };
}

export function maneuverText(m: Pick<Maneuver, "type" | "side" | "road">): string {
  switch (m.type) {
    case "depart": return m.road ? `Head along ${m.road}` : "Head off";  // buildManeuvers adds the direction
    case "continue": return `Continue ${onto(m.road)}`;
    case "slight": return `Keep ${m.side} ${onto(m.road)}`;
    case "turn": return `Turn ${m.side} ${onto(m.road)}`;
    case "sharp": return `Turn sharp ${m.side} ${onto(m.road)}`;
    case "uturn": return `Make a U-turn ${onto(m.road)}`;
    case "arrive": return "You have arrived";
  }
}

/**
 * Turn-by-turn steps from the route line and the names of its road pieces.
 *
 * The route's road pieces come in order with their lengths, so the point where
 * one piece ends and the next begins can be found along the line. A step is made
 * where the road name changes, or where the line bends by 40° or more even on
 * the same road (a junction turn). The angle between the direction just before
 * and just after that point says left or right, and how sharp.
 */
export function buildManeuvers(coordinates: number[][], segments: RouteSegmentLike[]): Maneuver[] {
  const line = coordinates.map((c) => [c[0], c[1]] as LonLat);
  if (line.length < 2) return [];
  const cum = cumulative(line);
  const total = cum[cum.length - 1];
  const segTotal = segments.reduce((sum, s) => sum + s.length_m, 0);
  // The first and last pieces may be cut where the start and end snap on; scale to the drawn line.
  const scale = segTotal > 0 ? total / segTotal : 1;
  const steps: Maneuver[] = [];
  const firstRoad = roadName(segments[0]?.name);
  steps.push({ type: "depart", side: null, road: firstRoad, at: 0, location: line[0], text: "" });
  const heading = compass(localBearing(line, cum, 0, true));
  steps[0].text = firstRoad ? `Head ${heading} on ${firstRoad}` : `Head ${heading}`;

  let current = firstRoad;
  let distance = 0;
  for (let i = 0; i < segments.length - 1; i++) {
    distance += segments[i].length_m * scale;
    if (distance <= 5 || distance >= total - 5) continue;
    const next = roadName(segments[i + 1].name);
    const angle = turnAngle(localBearing(line, cum, distance, false), localBearing(line, cum, distance, true));
    const kind = classify(angle);
    const renamed = next !== current;
    if (!renamed && Math.abs(angle) < 40) continue;
    if (!renamed && kind.type === "continue") continue;
    const step: Maneuver = { ...kind, road: next, at: distance, location: pointAt(line, cum, distance), text: "" };
    step.text = maneuverText(step);
    // Two steps within 15 m are one junction: keep the later, clearer one.
    const last = steps[steps.length - 1];
    if (last.type !== "depart" && distance - last.at < 15) steps.pop();
    steps.push(step);
    current = next;
  }
  steps.push({ type: "arrive", side: null, road: null, at: total, location: line[line.length - 1], text: "You have arrived" });
  return steps;
}

export function formatDistance(m: number): string {
  if (m >= 1000) return `${(m / 1000).toFixed(m >= 10_000 ? 0 : 1)} km`;
  if (m >= 100) return `${Math.round(m / 50) * 50} m`;
  return `${Math.max(10, Math.round(m / 10) * 10)} m`;
}

/** "In 200 m turn left onto Tripureshwor Marg" */
export function bannerText(step: Maneuver, metresAway: number): string {
  if (step.type === "arrive") return metresAway < 30 ? "You have arrived" : `In ${formatDistance(metresAway)} you arrive`;
  const action = step.text.charAt(0).toLowerCase() + step.text.slice(1);
  return metresAway < 30 ? step.text : `In ${formatDistance(metresAway)} ${action}`;
}
