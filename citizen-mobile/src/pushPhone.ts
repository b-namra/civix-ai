import { Platform } from "react-native";
import { apiRequest } from "./api/http";
import type { PushDeps } from "./push";

/** The real phone, through expo-notifications (loaded only when needed). */
export function phonePushDeps(signedIn: boolean): PushDeps {
  const platform = Platform.OS === "ios" || Platform.OS === "android" ? Platform.OS : "web";
  return {
    platform,
    signedIn,
    async permission() {
      const Notifications = await import("expo-notifications");
      const current = await Notifications.getPermissionsAsync();
      if (current.status === "granted") return "granted";
      const asked = await Notifications.requestPermissionsAsync();
      return asked.status === "granted" ? "granted" : "denied";
    },
    async token() {
      const Notifications = await import("expo-notifications");
      const Constants = (await import("expo-constants")).default;
      const projectId = (Constants.expoConfig?.extra as { eas?: { projectId?: string } } | undefined)?.eas?.projectId;
      return (await Notifications.getExpoPushTokenAsync(projectId ? { projectId } : undefined)).data;
    },
    async register(body) {
      await apiRequest("/alerts/devices", { method: "POST", body: JSON.stringify(body) });
    },
  };
}
