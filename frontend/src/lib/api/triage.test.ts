import { describe, expect, it } from "vitest";
import { bandWord, points, sourceWord, triageWord } from "./triage";

describe("suggested priority words", () => {
  it("names the source without ever saying AI", () => {
    expect(sourceWord({ value: 0.5, source: "SUGGESTED_BY_RULES" }, "en")).toBe("Suggested by rules");
    expect(sourceWord({ value: 0.95, source: "STAFF" }, "en")).toBe("Set by staff");
    expect(sourceWord({ value: null, source: "NOT_SCORED" }, "ne")).toBe("अझै अंक दिइएको छैन");
    for (const lang of ["en", "ne"] as const) for (const k of ["suggested", "staff", "notScored", "rulesNote", "why"] as const) expect(triageWord(k, lang)).not.toMatch(/\bAI\b|एआई/);
  });
  it("shows points and bands", () => {
    expect(points(0.58)).toBe("58");
    expect(points(null)).toBeNull();
    expect(bandWord("medium", "ne")).toBe("मध्यम");
    expect(bandWord("weird", "en")).toBe("");
  });
});

import { stateWord } from "@/lib/staff-labels";
describe("review state words", () => {
  it("never calls a not-yet-confirmed incident AI", () => {
    expect(stateWord("en", "AI_PROVISIONAL")).toBe("Not confirmed yet");
    expect(stateWord("ne", "AI_PROVISIONAL")).toBe("अझै पुष्टि भएको छैन");
    expect(stateWord("en", "VERIFIED_PUBLIC")).toBe("VERIFIED PUBLIC");
  });
});
