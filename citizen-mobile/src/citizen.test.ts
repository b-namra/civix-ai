import { describe, expect, it } from "vitest";
import {
  demoIncidents,
  demoSituation,
} from "./data/demo";
import {
  aroundSummary,
  canOfferSaferRoute,
  retryDelay,
  verificationCopy,
} from "./domain";

describe("Citizen Civix product behavior", () => {
  it("loads a map-ready public situation with drillable zones", () => {
    expect(demoSituation.zones.length).toBeGreaterThan(0);
    expect(
      demoSituation.incidents.every(
        (item) => item.coordinate.latitude && item.coordinate.longitude,
      ),
    ).toBe(true);
  });
  it("keeps evidence and public verification language understandable", () => {
    expect(demoIncidents[0]?.evidence.length).toBeGreaterThan(1);
    expect(verificationCopy("VERIFIED")).toBe("Verified by municipality");
    expect(verificationCopy("AI_PROVISIONAL")).toMatch(
      /awaiting municipal review/,
    );
  });
  it("only offers a safer route for material road disruption", () => {
    expect(canOfferSaferRoute(demoIncidents[0]!)).toBe(true);
    expect(
      canOfferSaferRoute({ ...demoIncidents[0]!, roadImpact: undefined }),
    ).toBe(false);
  });
  it("summarizes around-me disruption and bounds resilient retry delays", () => {
    const summary = aroundSummary(demoIncidents);
    expect(summary.severe).toBe(1);
    expect(summary.nearest).toBeDefined();
    expect(retryDelay(99)).toBe(30_000);
  });
});
