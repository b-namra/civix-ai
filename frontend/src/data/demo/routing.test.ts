import { describe, expect, it } from "vitest";
import { demoComparison, demoRiskGrid } from "./routing";

describe("routing demo adapter", () => {
  it("returns a continuous safer route with an explicit trade-off", () => {
    const result = demoComparison("NOW");
    expect(result.safest.geometry.coordinates.length).toBeGreaterThan(2);
    expect(result.safest.risk_score).toBeLessThan(result.fastest.risk_score);
    expect(result.safest.distance_m).toBeGreaterThan(result.fastest.distance_m);
    expect(result.comparison.risk_reduction).toBeCloseTo(result.fastest.risk_score - result.safest.risk_score);
    expect(result.comparison.risk_reduction).toBeGreaterThan(.3);
  });

  it("reroutes the fastest journey after the demo closure", () => {
    const result = demoComparison("NOW", true);
    expect(result.fastest.geometry.coordinates).toEqual(result.safest.geometry.coordinates);
    expect(result.fastest.road_segments.some((road) => road.physical_segment_id === "balkhu-bridge")).toBe(false);
  });

  it("labels forecast cells as modelled demo data", () => {
    const grid = demoRiskGrid("+3H");
    expect(grid.metadata.source).toBe("MODELLED_DEMO");
    expect(grid.metadata.disclaimer).toContain("not actual flood extent");
  });
});
