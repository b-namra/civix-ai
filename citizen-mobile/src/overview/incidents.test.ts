import { describe, expect, it } from "vitest";
import { boxIsStreetLevel, boxKey, mapPins, pinColour } from "./incidents";

describe("street-level incidents", () => {
  it("is street level up to 2 km across", () => {
    expect(boxIsStreetLevel([85.30, 27.70, 85.31, 27.71])).toBe(true);
    expect(boxIsStreetLevel([85.30, 27.70, 85.34, 27.71])).toBe(false);
  });
  it("keeps the box key steady for a tiny pan", () => {
    expect(boxKey([85.30001, 27.70001, 85.31001, 27.71001])).toBe(boxKey([85.30002, 27.70002, 85.31002, 27.71002]));
  });
  it("colours fixed problems green and the rest by seriousness", () => {
    expect(pinColour({ status: "RESOLVED", severity_band: "high" })).toBe("#2f9e44");
    expect(pinColour({ status: "ASSIGNED", severity_band: "high" })).toBe("#d92d3a");
    expect(pinColour({ status: "ASSIGNED", severity_band: "medium" })).toBe("#e8590c");
  });
  it("leaves out pins without a position", () => {
    const base = { report_category: "road_damage", status: "VERIFIED", report_count: 1, severity_band: "low" };
    expect(mapPins([{ ...base, id: "a", latitude: 27.7, longitude: 85.3 }, { ...base, id: "b", latitude: null, longitude: null }])).toHaveLength(1);
  });
});
