"use client";

import { setLang, useLang } from "@/lib/i18n";

/** English / नेपाली switch. The choice is remembered on this device. */
export function LangToggle({ className = "" }: { className?: string }) {
  const lang = useLang();
  return <div role="group" aria-label="Language" className={`inline-flex rounded-full bg-white p-0.5 shadow-sm ring-1 ring-line ${className}`}>
    {(["en", "ne"] as const).map((l) => <button key={l} type="button" aria-pressed={lang === l} lang={l} onClick={() => setLang(l)}
      className={`h-9 rounded-full px-3 text-xs font-bold ${lang === l ? "bg-brand-600 text-white" : "text-ink"}`}>{l === "en" ? "EN" : "नेपाली"}</button>)}
  </div>;
}
