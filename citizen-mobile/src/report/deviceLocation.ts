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
