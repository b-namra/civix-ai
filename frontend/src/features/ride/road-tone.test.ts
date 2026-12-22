import { describe, expect, it } from "vitest";
import { segmentAtTap, updateTone } from "./road-tone";

describe("updateTone", () => {
  it("makes closures red, slowdowns yellow and water blue", () => {
    expect(updateTone({ kind: "CLOSED", cause: "CONSTRUCTION" })).toBe("CLOSED");
    expect(updateTone({ kind: "SLOW", cause: "EVENT" })).toBe("CAUTION");
    expect(updateTone({ kind: "VEHICLE_RESTRICTION", cause: "ACCIDENT" })).toBe("CAUTION");
    expect(updateTone({ kind: "SLOW", cause: "WATERLOGGING" })).toBe("FLOOD");
  });
  it("keeps a closed road red even when the cause is flood", () => {
    expect(updateTone({ kind: "CLOSED", cause: "FLOOD" })).toBe("CLOSED");
  });
});

describe("segmentAtTap", () => {
  // Two segments of about 1.11 km each, going north along lon 85.3.
  const line = [[85.3, 27.7], [85.3, 27.71], [85.3, 27.72]];
  const segments = [
    { id: "a", physical_segment_id: "pa", name: "First road", length_m: 1110 },
    { id: "b", physical_segment_id: "pb", name: "Second road", length_m: 1110 },
  ];
  it("finds the segment under the tap", () => {
    expect(segmentAtTap(line, segments, [85.3, 27.703])?.id).toBe("a");
    expect(segmentAtTap(line, segments, [85.3, 27.717])?.id).toBe("b");
  });
  it("returns nothing for a tap far from the route", () => {
    expect(segmentAtTap(line, segments, [85.32, 27.703])).toBeNull();
  });
  it("copes with segment lengths that differ a little from the drawn line", () => {
    const longer = segments.map((s) => ({ ...s, length_m: s.length_m * 1.1 }));
    expect(segmentAtTap(line, longer, [85.3, 27.7195])?.id).toBe("b");
  });
});
