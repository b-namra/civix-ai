import { describe, expect, it } from "vitest";
import { getDeviceFix, isLowAccuracy, isUsable, type LocationApi } from "./location";

const api = (overrides: Partial<LocationApi> = {}): LocationApi => ({
  requestPermission: async () => "granted",
  servicesEnabled: async () => true,
  currentPosition: async () => ({ latitude: 27.7172, longitude: 85.324, accuracy: 9, timestamp: 1 }),
  ...overrides,
});

describe("device GPS", () => {
  it("returns the phone's own position and accuracy, not a made-up one", async () => {
    const result = await getDeviceFix(api());
    expect(result).toEqual({
      ok: true,
      fix: { latitude: 27.7172, longitude: 85.324, accuracyM: 9, timestamp: 1 },
    });
  });

  it("says why there is no position, and never invents one", async () => {
    expect(await getDeviceFix(api({ requestPermission: async () => "denied" }))).toEqual({
      ok: false,
      reason: "denied",
    });
    expect(await getDeviceFix(api({ servicesEnabled: async () => false }))).toEqual({
      ok: false,
      reason: "services_off",
    });
    const failing = api({
      currentPosition: async () => {
        throw new Error("no fix");
      },
    });
    expect(await getDeviceFix(failing)).toEqual({ ok: false, reason: "unavailable" });
  });

  it("gives up after the time limit", async () => {
    const hanging = api({ currentPosition: () => new Promise(() => undefined) });
    expect(await getDeviceFix(hanging, 20)).toEqual({ ok: false, reason: "timeout" });
  });

  it("rejects broken readings such as 0,0 and NaN", async () => {
    for (const [latitude, longitude] of [[0, 0], [Number.NaN, 85], [95, 10], [10, 200]]) {
      const bad = api({ currentPosition: async () => ({ latitude: latitude!, longitude: longitude!, accuracy: 5, timestamp: 1 }) });
      expect(await getDeviceFix(bad)).toEqual({ ok: false, reason: "unavailable" });
    }
    expect(isUsable(27.7, 85.3)).toBe(true);
  });

  it("warns when the fix is rough or its accuracy is unknown", () => {
    expect(isLowAccuracy({ latitude: 1, longitude: 1, accuracyM: 12, timestamp: 0 })).toBe(false);
    expect(isLowAccuracy({ latitude: 1, longitude: 1, accuracyM: 250, timestamp: 0 })).toBe(true);
    expect(isLowAccuracy({ latitude: 1, longitude: 1, accuracyM: null, timestamp: 0 })).toBe(true);
  });
});
