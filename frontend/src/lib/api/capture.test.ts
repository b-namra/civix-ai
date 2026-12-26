import { describe, expect, it } from "vitest";
import { isoWithOffset, kathmanduTime, mediaCaptureEntry, stampLines, freshFix } from "./capture";
import { cameraProblem } from "@/features/report/camera-capture";

describe("capture details", () => {
  it("writes the time with the device's UTC offset", () => {
    const iso = isoWithOffset(new Date("2026-12-26T05:57:10Z"));
    expect(iso).toMatch(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}$/);
    expect(new Date(iso).toISOString()).toBe("2026-12-26T05:57:10.000Z");
  });
  it("sends a gallery photo as an upload with nothing recorded", () => {
    expect(mediaCaptureEntry("m1", undefined)).toEqual({ media_asset_id: "m1", source: "upload" });
    expect(mediaCaptureEntry("m1", { source: "upload", capturedAt: "x", latitude: 27.7, longitude: 85.3 })).toEqual({ media_asset_id: "m1", source: "upload" });
  });
  it("sends an in-app photo with time, place and accuracy", () => {
    expect(mediaCaptureEntry("m1", { source: "in_app", capturedAt: "2026-12-26T11:42:10+05:45", latitude: 27.70112, longitude: 85.30018, accuracyM: 8 }))
      .toEqual({ media_asset_id: "m1", source: "in_app", captured_at: "2026-12-26T11:42:10+05:45", latitude: 27.70112, longitude: 85.30018, accuracy_m: 8 });
  });
  it("leaves out values the server would refuse instead of failing the report", () => {
    expect(mediaCaptureEntry("m1", { source: "in_app", capturedAt: "t", latitude: 0, longitude: 0, accuracyM: 5 })).toEqual({ media_asset_id: "m1", source: "in_app", captured_at: "t" });
    expect(mediaCaptureEntry("m1", { source: "in_app", latitude: 27.7, longitude: 85.3, accuracyM: 0 })).toEqual({ media_asset_id: "m1", source: "in_app", latitude: 27.7, longitude: 85.3 });
  });
  it("stamps Kathmandu time, coordinates, accuracy and road in both languages", () => {
    const s = { capturedAt: "2026-12-26T05:57:10Z", latitude: 27.70112, longitude: 85.30018, accuracyM: 8, roadName: "Bagmati Road" };
    expect(stampLines(s, "en")).toEqual(["26 Dec 2026, 11:42:10 (Kathmandu)", "27.70112, 85.30018 ±8 m", "Bagmati Road"]);
    const ne = stampLines(s, "ne");
    expect(ne[0]).toContain("११:४२:१०");
    expect(ne[1]).toBe("२७.७०११२, ८५.३००१८ ±८ मि.");
    expect(stampLines({ capturedAt: "2026-12-26T05:57:10Z" }, "en")[1]).toBe("Location not recorded");
    expect(kathmanduTime("bad", "en")).toBe("");
  });
  it("never waits forever for GPS, and returns nothing when it is refused", async () => {
    const refused = { getCurrentPosition: (_ok: PositionCallback, err: PositionErrorCallback) => err({ code: 1 } as GeolocationPositionError) } as unknown as Geolocation;
    expect(await freshFix(50, refused)).toBeNull();
    const silent = { getCurrentPosition: () => undefined } as unknown as Geolocation;
    expect(await freshFix(10, silent)).toBeNull();
    expect(await freshFix(10, undefined)).toBeNull();
  });
  it("tells a refused camera from a missing one", () => {
    expect(cameraProblem({ name: "NotAllowedError" })).toBe("denied");
    expect(cameraProblem({ name: "NotFoundError" })).toBe("none");
    expect(cameraProblem(new Error("x"))).toBe("failed");
  });
});
