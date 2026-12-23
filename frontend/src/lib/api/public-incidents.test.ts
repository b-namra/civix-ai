import { describe, expect, it } from "vitest";
import { boxIsStreetLevel, boxKey, pinColour, pinsToFeatures } from "./public-incidents";

describe("public incidents", () => {
  it("treats a box up to 2 km as street level and a wider one as not", () => {
    expect(boxIsStreetLevel([85.30, 27.70, 85.31, 27.71])).toBe(true);
    expect(boxIsStreetLevel([85.30, 27.70, 85.34, 27.71])).toBe(false);
  });
  it("keeps the box key steady for a tiny pan", () => {
    expect(boxKey([85.30001, 27.70001, 85.31001, 27.71001])).toBe(boxKey([85.30002, 27.70002, 85.31002, 27.71002]));
  });
  it("colours fixed problems green and the rest by how serious they are", () => {
    expect(pinColour({ status: "RESOLVED", severity_band: "high" })).toBe("#2f9e44");
    expect(pinColour({ status: "ASSIGNED", severity_band: "high" })).toBe("#d92d3a");
    expect(pinColour({ status: "ASSIGNED", severity_band: "low" })).toBe("#d19a00");
  });
  it("draws only pins that have a position", () => {
    const base = { id: "a", category: "POTHOLE", report_category: "road_damage", status: "VERIFIED", report_count: 2, severity_band: "low", last_update: null };
    const fc = pinsToFeatures([{ ...base, latitude: 27.7, longitude: 85.3 }, { ...base, id: "b", latitude: null, longitude: null }]);
    expect(fc.features).toHaveLength(1);
  });
});
