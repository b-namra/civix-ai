/** What the app remembers between launches: language, whether onboarding is done, guest mode. */
import AsyncStorage from "@react-native-async-storage/async-storage";
import type { Locale } from "../i18n";

export interface Prefs {
  locale: Locale;
  onboarded: boolean;
  /** The person chose "Continue as guest" and has not signed in since. */
  guest: boolean;
}
export const DEFAULT_PREFS: Prefs = { locale: "en", onboarded: false, guest: false };
const KEY = "civix.prefs.v1";

export interface KeyValue {
  getItem(key: string): Promise<string | null>;
  setItem(key: string, value: string): Promise<void>;
}

/** Read the saved prefs; anything missing or damaged falls back to the defaults. */
export async function loadPrefs(store: KeyValue = AsyncStorage): Promise<Prefs> {
  try {
    const raw = await store.getItem(KEY);
    if (!raw) return DEFAULT_PREFS;
    const parsed = JSON.parse(raw) as Partial<Prefs>;
    return {
      locale: parsed.locale === "ne" ? "ne" : "en",
      onboarded: parsed.onboarded === true,
      guest: parsed.guest === true,
    };
  } catch {
    return DEFAULT_PREFS;
  }
}

export async function savePrefs(prefs: Prefs, store: KeyValue = AsyncStorage): Promise<void> {
  try {
    await store.setItem(KEY, JSON.stringify(prefs));
  } catch {
    /* the app still works; it will ask again next time */
  }
}
