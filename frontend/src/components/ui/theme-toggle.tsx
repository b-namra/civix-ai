"use client";

import { setChoice, useThemeChoice, type ThemeChoice } from "@/lib/theme";
import { useT } from "@/lib/i18n";

const NEXT: Record<ThemeChoice, ThemeChoice> = { light: "dark", dark: "system", system: "light" };

/**
 * Light / Dark / System, as one small button that steps through the three, so it fits in the
 * existing headers without moving anything. Shown only on screens that support both modes.
 */
export function ThemeToggle({ className = "" }: { className?: string }) {
  const choice = useThemeChoice();
  const { lang } = useT();
  const words: Record<ThemeChoice, string> = lang === "ne" ? { light: "उज्यालो", dark: "अँध्यारो", system: "स्वतः" } : { light: "Light", dark: "Dark", system: "System" };
  const label = lang === "ne" ? `रङ: ${words[choice]}। बदल्न थिच्नुहोस्` : `Colour mode: ${words[choice]}. Press to change`;
  return <button type="button" aria-label={label} title={label} onClick={() => setChoice(NEXT[choice])}
    className={`theme-toggle h-9 shrink-0 rounded-full bg-white px-3 text-xs font-bold text-ink shadow-sm ring-1 ring-line ${className}`}>{lang === "ne" ? `रङ: ${words[choice]}` : `Theme: ${words[choice]}`}</button>;
}

/** Light, Dark and System as three buttons, for Profile and the staff menu (works on phones). */
export function ThemeChoiceGroup({ className = "" }: { className?: string }) {
  const choice = useThemeChoice();
  const { lang } = useT();
  const words: Record<ThemeChoice, string> = lang === "ne" ? { light: "उज्यालो", dark: "अँध्यारो", system: "उपकरण अनुसार" } : { light: "Light", dark: "Dark", system: "System" };
  return <div role="radiogroup" aria-label={lang === "ne" ? "रङ" : "Theme"} className={`inline-flex rounded-full bg-white p-0.5 shadow-sm ring-1 ring-line ${className}`}>
    {(["light", "dark", "system"] as const).map((c) => <button key={c} type="button" role="radio" aria-checked={choice === c} onClick={() => setChoice(c)}
      className={`h-11 rounded-full px-4 text-sm font-bold ${choice === c ? "bg-brand-600 text-white" : "text-ink"}`}>{words[c]}</button>)}
  </div>;
}
