import { describe, expect, it } from "vitest";
import { demoMyReports } from "../data/demo";
import { reportFromApi, roadStatusFromApi, type MineRow } from "./mapping";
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

  it("reads a road status the way the API words it, and shows nothing when it is absent or unknown", () => {
    expect(
      roadStatusFromApi({
        status: "LIKELY_BLOCKED",
        confidence: 0.61,
        reasons: [{ code: "INDEPENDENT_CITIZENS" }, "NEW_ACCOUNTS_DISCOUNTED"],
      }),
    ).toEqual({
      status: "LIKELY_BLOCKED",
      confidence: 0.61,
      reasons: ["INDEPENDENT_CITIZENS", "NEW_ACCOUNTS_DISCOUNTED"],
    });
    expect(roadStatusFromApi({ status: "CAUTION" })).toEqual({ status: "CAUTION", confidence: 0, reasons: [] });
    expect(roadStatusFromApi(undefined)).toBeNull();
    expect(roadStatusFromApi(null)).toBeNull();
    expect(roadStatusFromApi({ status: "SOMETHING_NEW" })).toBeNull();
  });

  it("finds the road status on the report or on its incident, and never invents one", () => {
    const base: MineRow = {
      observation_id: "o", client_id: null, category: "FLOOD", description: null, latitude: 1,
      longitude: 1, observed_at: null, received_at: null,
      incident: {
        id: "i", status: "VERIFIED", resolved_at: null, confirmed_by_reporter: false,
        can_respond: false, respond_until: null, resolution: null,
      },
    };
    expect(reportFromApi(base).roadStatus).toBeNull();
    expect(reportFromApi({ ...base, road_status: { status: "CLOSED" } }).roadStatus?.status).toBe("CLOSED");
    const nested = { ...base, incident: { ...base.incident!, road_status: { status: "CAUTION" } } };
    expect(reportFromApi(nested as MineRow).roadStatus?.status).toBe("CAUTION");
  });

  it("carries the signed after-photo link through when the API provides one", () => {
    const row: MineRow = {
      observation_id: "o", client_id: null, category: null, description: null, latitude: null,
      longitude: null, observed_at: null, received_at: null,
      incident: {
        id: "i", status: "RESOLVED", resolved_at: "2026-07-01T00:00:00Z", confirmed_by_reporter: false,
        can_respond: true, respond_until: "2026-07-08T00:00:00Z",
        resolution: { resolution_type: "REPAIRED", note: null, after_photo_recorded: true, after_photo_url: "https://files.example/after.jpg?sig=x" },
      },
    };
    expect(reportFromApi(row).incident?.resolution?.afterPhotoUrl).toBe("https://files.example/after.jpg?sig=x");
    row.incident!.resolution!.after_photo_url = null;
    expect(reportFromApi(row).incident?.resolution?.afterPhotoUrl).toBeNull();
  });
});

describe("photo check from the API", () => {
  it("reads an assessed photo, strongest finding first", async () => {
    const { photoAiFromApi } = await import("./mapping");
    const ai = photoAiFromApi({ status: "assessed", detections: [{ class: "pothole", category: "ROAD_DAMAGE", confidence: 0.91 }] });
    expect(ai).toEqual({ status: "assessed", detections: [{ label: "pothole", category: "ROAD_DAMAGE", confidence: 0.91 }] });
  });
  it("keeps pending, and shows nothing for a status it does not know or no photo", async () => {
    const { photoAiFromApi } = await import("./mapping");
    expect(photoAiFromApi({ status: "pending" })?.status).toBe("pending");
    expect(photoAiFromApi({ status: "weird" })).toBeNull();
    expect(photoAiFromApi(null)).toBeNull();
  });
});
