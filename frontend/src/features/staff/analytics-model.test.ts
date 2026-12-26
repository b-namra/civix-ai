import { expect, it } from "vitest";
import type { Incident } from "@/types";
import { analyse } from "./analytics-model";

const NOW = Date.parse("2026-12-23T06:00:00Z");
const inc = (over: Partial<Incident>): Incident => ({ id: "x", category: "ROAD_DAMAGE", status: "UNVERIFIED", severity: "high", firstDetected: "2026-12-23T01:00:00Z", updatedAt: "2026-12-23T02:00:00Z", ...over }) as Incident;

it("counts open, new, resolved, unassigned and groups", () => {
  const a = analyse([
    inc({ id: "1" }),
    inc({ id: "2", status: "ASSIGNED", assignment: { team: "Crew" } as Incident["assignment"] }),
    inc({ id: "3", status: "RESOLVED", firstDetected: "2026-12-20T00:00:00Z", updatedAt: "2026-12-20T10:00:00Z" }),
    inc({ id: "4", status: "RESOLVED", category: "GARBAGE", firstDetected: "2026-11-01T00:00:00Z", updatedAt: "2026-11-02T00:00:00Z" }),
    inc({ id: "5", status: "RESOLVED", firstDetected: "2026-12-21T00:00:00Z", updatedAt: "2026-12-21T04:00:00Z" }),
  ], NOW);
  expect(a.total).toBe(5);
  expect(a.open).toBe(2);
  expect(a.openUnassigned).toBe(1);
  expect(a.newInWeek).toBe(4);
  expect(a.resolvedInWeek).toBe(2);
  expect(a.medianResolveHours).toBe(10);
  expect(a.byStatus[0]).toEqual(["RESOLVED", 3]);
  expect(a.byCategory.find(([c]) => c === "GARBAGE")?.[1]).toBe(1);
  expect(a.perDay).toHaveLength(14);
  expect(a.perDay.at(-1)).toEqual({ day: "2026-12-23", count: 2 });
});

it("has no typical time with fewer than three resolved incidents, and handles none", () => {
  expect(analyse([inc({ status: "RESOLVED" })], NOW).medianResolveHours).toBeNull();
  const none = analyse([], NOW);
  expect(none.total).toBe(0);
  expect(none.perDay.every((d) => d.count === 0)).toBe(true);
});
