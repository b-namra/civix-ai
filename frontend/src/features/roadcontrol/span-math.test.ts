import { describe, expect, it } from "vitest";
import { bearingBetween, confirmSentence, lineLength, metresBetween, pointAtDistance, untilIso, whenWords, type LonLat } from "./span-math";

const line: LonLat[] = [[85.3, 27.7], [85.301, 27.7], [85.302, 27.7]]; // about 98 m + 98 m

describe("distances along a line", () => {
  it("measures a line and finds the point at a distance, within a metre", () => {
    const total = lineLength(line);
    expect(total).toBeGreaterThan(195); expect(total).toBeLessThan(199);
    const at = pointAtDistance(line, 150);
    expect(metresBetween(line[0]!, at.point)).toBeGreaterThan(149); expect(metresBetween(line[0]!, at.point)).toBeLessThan(151);
    expect(at.clamped).toBe(false);
    expect(Math.round(at.bearing)).toBe(90); // heading east
  });
  it("clamps to the end when asked for more than the line", () => {
    const at = pointAtDistance(line, 5000);
    expect(at.clamped).toBe(true);
    expect(at.point).toEqual(line[2]);
  });
  it("gives a bearing", () => {
    expect(Math.round(bearingBetween([85.3, 27.7], [85.3, 27.71]))).toBe(0);
  });
});

describe("until when", () => {
  const now = new Date("2026-12-23T10:00:00Z"); // 3:45 PM in Kathmandu
  it("turns the choices into times", () => {
    expect(untilIso("2h", now, "")).toBe("2026-12-23T12:00:00.000Z");
    expect(untilIso("1d", now, "")).toBe("2026-12-24T10:00:00.000Z");
    expect(untilIso("1w", now, "")).toBe("2026-12-30T10:00:00.000Z");
    expect(untilIso("reopened", now, "")).toBeNull();
    expect(untilIso("pick", now, "")).toBeNull();
    expect(untilIso("pick", now, "2026-12-23T18:00")).toBe("2026-12-23T12:15:00.000Z");
  });
  it("'today' is 11:59 PM in Kathmandu", () => {
    expect(untilIso("today", now, "")).toBe("2026-12-23T18:14:00.000Z");
  });
  it("says it in words", () => {
    expect(whenWords("2026-12-23T12:15:00.000Z", now)).toBe("6:00 PM today");
    expect(whenWords("2026-12-24T04:15:00.000Z", now)).toBe("10:00 AM tomorrow");
    expect(whenWords("2027-01-03T12:15:00.000Z", now)).toBe("6:00 PM on 3 Jan");
  });
});

describe("the confirmation sentence", () => {
  const now = new Date("2026-12-23T10:00:00Z");
  const base = { metres: 64.2, road: "Tripureshwar Marg", now, lang: "en" as const };
  it("closes", () => expect(confirmSentence({ ...base, what: "CLOSED", untilIso: "2026-12-23T12:15:00.000Z" })).toBe("Close 64 m of Tripureshwar Marg until 6:00 PM today"));
  it("one-way says towards where", () => expect(confirmSentence({ ...base, what: "ONE_WAY", towards: "Maitighar", untilIso: null })).toBe("Make 64 m of Tripureshwar Marg one-way towards Maitighar until reopened"));
  it("caution", () => expect(confirmSentence({ ...base, what: "SLOW", untilIso: null })).toContain("slow"));
  it("Nepali", () => expect(confirmSentence({ ...base, lang: "ne", what: "CLOSED", untilIso: null })).toContain("बन्द गर्ने"));
});
