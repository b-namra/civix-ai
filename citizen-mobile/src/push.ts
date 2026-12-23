/**
 * Register this phone for push alerts (`POST /alerts/devices`, Expo push tokens).
 * Asked for at a sensible moment, when the person taps "Turn on notifications", never at launch.
 */
import type { Locale } from "./i18n";

export type PushResult = "on" | "denied" | "unsupported" | "needs_account" | "failed";

export interface PushDeps {
  platform: "ios" | "android" | "web";
  signedIn: boolean;
  /** Ask the phone for permission (shows the system prompt only when it has not been decided). */
  permission(): Promise<"granted" | "denied">;
  token(): Promise<string>;
  register(body: { token: string; platform: string; language: Locale }): Promise<void>;
}

export async function enablePush(deps: PushDeps, language: Locale): Promise<PushResult> {
  if (deps.platform === "web") return "unsupported";
  if (!deps.signedIn) return "needs_account";
  try {
    if ((await deps.permission()) !== "granted") return "denied";
    const token = await deps.token();
    await deps.register({ token, platform: deps.platform, language });
    return "on";
  } catch {
    return "failed";
  }
}
