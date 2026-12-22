import { describe, expect, it } from "vitest";
import type { Incident } from "@/types";
import { applyFilter, groupCounts, NO_FILTER, statusGroup } from "./queue-filters";

const make = (id: string, over: Partial<Incident>): Incident => ({
  id, title: "Pothole", category: "POTHOLE", locationName: "Kalanki", location: { latitude: 27.7, longitude: 85.3 }, status: "UNVERIFIED", severity: "moderate", severityScore: 0.5,
  priorityScore: 0.5, confidence: 0.8, firstDetected: "2026-01-01T00:00:00Z", updatedAt: "2026-01-01T00:00:00Z", observationCount: 1, summary: "", affectedInfrastructure: [], nearbyFacilities: [], riskFactors: [],
  provenance: { provider: "t", observedAt: "", fetchedAt: "", freshness: "fresh", transformation: "" }, timeline: [], ...over,
});
const items = [
  make("a", { severity: "critical", status: "ASSIGNED", assignment: { team: "Ward 5 road crew", dueAt: "", notes: "" } }),
  make("b", { severity: "low", status: "RESOLVED", category: "ILLEGAL_DUMPING", title: "Dumping" }),
  make("c", { severity: "moderate", status: "UNVERIFIED", priorityScore: 0.9 }),
  make("d", { severity: "moderate", status: "DETECTED", priorityScore: 0.2 }),
];

describe("queue filters", () => {
  it("groups statuses", () => {
    expect(statusGroup("IN_PROGRESS")).toBe("ASSIGNED");
    expect(statusGroup("DISMISSED")).toBe("DONE");
    expect(statusGroup("SOMETHING_NEW")).toBe("NEW");
  });
  it("sorts by severity, then priority", () => {
    expect(applyFilter(items, NO_FILTER).map((i) => i.id)).toEqual(["a", "c", "d", "b"]);
  });
  it("filters by status group, severity and category together", () => {
    expect(applyFilter(items, { ...NO_FILTER, status: "NEW" }).map((i) => i.id)).toEqual(["c", "d"]);
    expect(applyFilter(items, { ...NO_FILTER, severity: "critical" }).map((i) => i.id)).toEqual(["a"]);
    expect(applyFilter(items, { ...NO_FILTER, category: "ILLEGAL_DUMPING", status: "DONE" }).map((i) => i.id)).toEqual(["b"]);
    expect(applyFilter(items, { ...NO_FILTER, category: "ILLEGAL_DUMPING", status: "NEW" })).toEqual([]);
  });
  it("searches title, place and the assigned team", () => {
    expect(applyFilter(items, { ...NO_FILTER, text: "ward 5" }).map((i) => i.id)).toEqual(["a"]);
    expect(applyFilter(items, { ...NO_FILTER, text: "dumping" }).map((i) => i.id)).toEqual(["b"]);
  });
  it("counts each group", () => {
    expect(groupCounts(items)).toEqual({ ALL: 4, NEW: 2, VERIFIED: 0, ASSIGNED: 1, DONE: 1 });
  });
});
