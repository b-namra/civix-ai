/** The phone's real GPS, through expo-location, shaped for ./location.ts. */
import * as Location from "expo-location";
import { getDeviceFix, type FixResult, type LocationApi } from "./location";

const expoLocation: LocationApi = {
  async requestPermission() {
    const result = await Location.requestForegroundPermissionsAsync();
    return result.status === "granted" ? "granted" : "denied";
  },
  servicesEnabled: () => Location.hasServicesEnabledAsync(),
  async currentPosition() {
    const position = await Location.getCurrentPositionAsync({
      accuracy: Location.Accuracy.High,
    });
    return {
      latitude: position.coords.latitude,
      longitude: position.coords.longitude,
      accuracy: position.coords.accuracy ?? null,
      timestamp: position.timestamp,
    };
  },
};

export const readDeviceFix = (): Promise<FixResult> => getDeviceFix(expoLocation);

/** A position only if the person already allowed location: it never shows the system prompt. */
export async function readFixIfAllowed(): Promise<FixResult> {
  const permission = await Location.getForegroundPermissionsAsync();
  if (permission.status !== "granted") return { ok: false, reason: "denied" };
  return getDeviceFix(expoLocation);
}

/** Show the system location prompt (used from onboarding, once the reason has been explained). */
export async function askForLocation(): Promise<"granted" | "denied"> {
  return expoLocation.requestPermission();
}
