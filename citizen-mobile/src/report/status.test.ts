import { describe, expect, it } from "vitest";
import { demoMyReports } from "../data/demo";
import { reportFromApi } from "./mapping";
import { canAnswer, daysLeft, progressIndex, roadStatusKey, stageOf, wasNotCounted, type MyReport } from "./status";

const byId = (id: string): MyReport => demoMyReports.find((r) => r.observationId === id)!;

describe("what a citizen sees about a report", () => {
  it("follows the incident through every state the API can give", () => {
    const stages = Object.fromEntries(demoMyReports.map((r) => [r.observationId, stageOf(r)]));
    expect(stages).toEqual({
      d1: "received",
      d2: "review",
      d3: "in_progress",
      d4: "fixed",
      d5: "confirmed",
      d6: "reopened",
    });
    expect(progressIndex("in_progress")).toBeGreaterThan(progressIndex("review"));
    expect(progressIndex("reopened")).toBe(-1);
  });

  it("offers confirm / not fixed only while the 7 days last and only once", () => {
    const resolved = byId("d4");
    expect(canAnswer(resolved)).toBe(true);
    expect(daysLeft(resolved)).toBeGreaterThanOrEqual(4);
    const later = Date.parse(resolved.incident!.respondUntil!) + 1000;
    expect(canAnswer(resolved, later)).toBe(false);
    expect(canAnswer(byId("d5"))).toBe(false); // already confirmed
    expect(canAnswer(byId("d3"))).toBe(false); // not resolved yet
  });

  it("reads the API rows, including a road status when the API sends one", () => {
    const row = {
      observation_id: "o1", client_id: "c1", category: "FLOOD", description: null,
      latitude: 27.7, longitude: 85.3, observed_at: null, received_at: null,
      incident: {
        id: "i1", status: "RESOLVED", resolved_at: "2026-07-01T00:00:00Z", confirmed_by_reporter: false,
        can_respond: true, respond_until: "2026-07-08T00:00:00Z",
        resolution: { resolution_type: "REPAIRED", note: "done", after_photo_recorded: true, after_photo_url: null },
      },
      road_status: { status: "LIKELY_BLOCKED" as const, confidence: 0.6, reasons: ["INDEPENDENT_CITIZENS"] },
    };
    const mapped = reportFromApi(row);
    expect(mapped.incident?.resolution?.afterPhotoRecorded).toBe(true);
    expect(mapped.roadStatus?.status).toBe("LIKELY_BLOCKED");
    expect(reportFromApi({ ...row, road_status: undefined }).roadStatus).toBeNull();
  });

  it("puts road status in plain words and says when a report was not counted", () => {
    expect(roadStatusKey("CAUTION")).toBe("roadCaution");
    expect(roadStatusKey("LIKELY_BLOCKED")).toBe("roadLikelyBlocked");
    expect(roadStatusKey("CLOSED")).toBe("roadClosed");
    expect(wasNotCounted({ status: "UNKNOWN", confidence: 0, reasons: ["ANONYMOUS_IGNORED"] })).toBe(true);
    expect(wasNotCounted({ status: "CAUTION", confidence: 0.3, reasons: ["CITIZEN_BLOCKED"] })).toBe(false);
    expect(wasNotCounted(null)).toBe(false);
  });
});
