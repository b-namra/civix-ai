import { describe, expect, it } from "vitest";
import { routePassesNear } from "./route-options";
describe("routePassesNear", () => {
  const line = { geometry: { type: "LineString" as const, coordinates: [[85.30, 27.70], [85.31, 27.70]] } } as unknown as Parameters<typeof routePassesNear>[0];
  it("is true for a point on the route and false for one a few hundred metres away", () => {
    expect(routePassesNear(line, { lat: 27.70005, lon: 85.305 })).toBe(true);
    expect(routePassesNear(line, { lat: 27.7040, lon: 85.305 })).toBe(false);
  });
});
