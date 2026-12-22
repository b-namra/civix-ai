import type { PublicRoadUpdate } from "@/types/road-updates";
import type { RoadStatusKey } from "@/components/ui/kit";
import { cumulative, project, type LonLat } from "./geo";

/**
 * Which colour an official road update gets on the map. A closure is red; anything that
 * only slows or limits traffic is yellow; water on the road (flood, waterlogging) is
 * blue whatever the restriction, because that is the warning people need.
 * ("Likely blocked" comes from citizen reports and is shown when a road is tapped.)
 */
export function updateTone(update: Pick<PublicRoadUpdate, "kind" | "cause">): RoadStatusKey {
  if (update.kind === "CLOSED") return "CLOSED";
  if (update.cause === "FLOOD" || update.cause === "WATERLOGGING") return "FLOOD";
  return "CAUTION";
}

export interface SegmentSpan { id: string; physical_segment_id: string; name: string; length_m: number }

/**
 * Which road segment of a route is at a tapped point. The route is one line and its
 * segments follow each other along it, so the tap's distance along the line is matched
 * against the segments' lengths (scaled to the drawn line, which is not exactly the same
 * length). Returns null when the tap is far from the line.
 */
export function segmentAtTap<T extends SegmentSpan>(coordinates: number[][], segments: T[], tap: LonLat, maxOffsetM = 60): T | null {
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
  return segments[segments.length - 1];
}
