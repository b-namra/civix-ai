import { describe, expect, it } from "vitest";
import type { LiveRoute, RouteSegment } from "./api";
import { arrivalOf, flaggedAlong, routePassesNear, boundsOfPoints, departureIso, formatKm, formatMin, roadsAlong, segmentAtTap } from "./model";

const seg = (id: string, name: string, length_m: number): RouteSegment => ({
  id, physical_segment_id: id, name, highway_class: "primary", length_m, access: "yes", partial: false,
});
const route = (over: Partial<LiveRoute> = {}): LiveRoute => ({
  id: "r", vehicle: "CAR", geometry: { type: "LineString", coordinates: [[85.3, 27.7], [85.31, 27.7]] },
  distance_m: 1000, duration_seconds: 600, road_segments: [], warnings: [], ...over,
});

describe("route model", () => {
  it("leaves now for choice 0 and later otherwise", () => {
    const now = new Date("2026-12-23T08:00:00Z");
    expect(departureIso(0, now)).toBeUndefined();
    expect(departureIso(30, now)).toBe("2026-12-23T08:30:00.000Z");
  });
  it("formats minutes and distance for people", () => {
    expect(formatMin(20)).toBe("1 min");
    expect(formatMin(5400)).toBe("1 h 30 min");
    expect(formatKm(420)).toBe("420 m");
    expect(formatKm(2540)).toBe("2.5 km");
  });
  it("uses the server's arrival time, or adds the duration to the departure", () => {
    expect(arrivalOf(route({ arrive_at: "2026-12-23T09:00:00Z" }))).toBe("2026-12-23T09:00:00Z");
    expect(arrivalOf(route({ depart_at: "2026-12-23T08:00:00Z" }))).toBe("2026-12-23T08:10:00.000Z");
  });
  it("lists the roads along the route once each in a row", () => {
    const r = route({ road_segments: [seg("1", "A Road", 5), seg("2", "A Road", 5), seg("3", "", 5), seg("4", "B Road", 5)] });
    expect(roadsAlong(r)).toEqual(["A Road", "B Road"]);
  });
  it("finds the segment under a tap and ignores taps far from the line", () => {
    const segments = [seg("west", "West", 500), seg("east", "East", 500)];
    const line = [[85.3, 27.7], [85.31, 27.7]];
    expect(segmentAtTap(line, segments, [85.3025, 27.7])?.id).toBe("west");
    expect(segmentAtTap(line, segments, [85.3075, 27.7])?.id).toBe("east");
    expect(segmentAtTap(line, segments, [85.3075, 27.71])).toBeNull();
  });
  it("computes bounds, and null for no points", () => {
    expect(boundsOfPoints([[1, 2], [3, 0]])).toEqual([1, 0, 3, 2]);
    expect(boundsOfPoints([])).toBeNull();
  });
  it("flags the roads on the route that the city overview marks as not OK", () => {
    const r = route({ road_segments: [seg("a", "A", 5), seg("b", "B", 5), seg("b", "B", 5)] });
    const flagged = flaggedAlong(r, [
      { properties: { road_stretch_id: "b", status: "CLOSED", name: "B Road" } },
      { properties: { road_stretch_id: "z", status: "CAUTION", name: "Elsewhere" } },
    ]);
    expect(flagged).toEqual([{ stretchId: "b", name: "B Road", status: "CLOSED" }]);
  });
  it("knows when a route passes close to a problem", () => {
    const r = route({ geometry: { type: "LineString", coordinates: [[85.3, 27.7], [85.31, 27.7]] } });
    expect(routePassesNear(r, { lat: 27.70005, lon: 85.305 })).toBe(true);
    expect(routePassesNear(r, { lat: 27.704, lon: 85.305 })).toBe(false);
  });
});
