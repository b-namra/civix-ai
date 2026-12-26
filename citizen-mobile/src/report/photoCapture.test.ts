import { describe, expect, it } from "vitest";
import { inAppCapture, isoWithOffset, mediaCaptureEntry, stampLines } from "./photoCapture";

describe("photo capture details", () => {
  it("keeps the time with its offset", () => {
    const iso = isoWithOffset(new Date("2026-12-26T05:57:10Z"));
    expect(iso).toMatch(/[+-]\d{2}:\d{2}$/);
    expect(new Date(iso).toISOString()).toBe("2026-12-26T05:57:10.000Z");
  });
  it("sends in_app with time and place, upload with nothing", () => {
    const c = inAppCapture(new Date("2026-12-26T05:57:10Z"), { latitude: 27.7, longitude: 85.3, accuracyM: 9, timestamp: 0 });
    expect(mediaCaptureEntry("m", c)).toMatchObject({ media_asset_id: "m", source: "in_app", latitude: 27.7, longitude: 85.3, accuracy_m: 9 });
    expect(mediaCaptureEntry("m", undefined)).toEqual({ media_asset_id: "m", source: "upload" });
    expect(mediaCaptureEntry("m", { source: "upload" })).toEqual({ media_asset_id: "m", source: "upload" });
  });
  it("without a GPS fix the photo is still in_app, with no position", () => {
    const c = inAppCapture(new Date(), undefined);
    expect(mediaCaptureEntry("m", c)).not.toHaveProperty("latitude");
    expect(stampLines(c, "en")[1]).toBe("Location not recorded");
    expect(stampLines(c, "ne")[1]).toBe("स्थान रेकर्ड भएन");
  });
  it("drops a 0,0 fix", () => {
    expect(inAppCapture(new Date(), { latitude: 0, longitude: 0, accuracyM: 5, timestamp: 0 }).latitude).toBeUndefined();
  });
});
