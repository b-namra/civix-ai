"use client";

import { useSyncExternalStore } from "react";

/** Light, dark or follow the device. Remembered on this device. */
export type ThemeChoice = "light" | "dark" | "system";
const KEY = "civix.theme";
const EVENT = "civix-theme";

/** Screens that use the black, white and grey colours so far. Others keep the old colours. */
export const isMonoPath = (path: string) => path === "/" || path.startsWith("/overview") || path.startsWith("/staff/incidents");

/** Runs in <head> before the page is drawn, so the wrong mode never flashes. Keep it in step with apply(). */
export const THEME_HEAD_SCRIPT = `(function(){try{var d=document.documentElement,p=location.pathname;if(p==="/"||p.indexOf("/overview")===0||p.indexOf("/staff/incidents")===0)d.classList.add("mono");var c=localStorage.getItem("${KEY}")||"system";var k=c==="dark"||(c==="system"&&window.matchMedia&&matchMedia("(prefers-color-scheme: dark)").matches);d.setAttribute("data-theme",k?"dark":"light");}catch(e){}})();`;

export function readChoice(): ThemeChoice {
  if (typeof window === "undefined") return "system";
  const value = window.localStorage.getItem(KEY);
  return value === "light" || value === "dark" ? value : "system";
}
const systemDark = () => typeof window !== "undefined" && !!window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
export const resolve = (choice: ThemeChoice): "light" | "dark" => (choice === "system" ? (systemDark() ? "dark" : "light") : choice);

export function applyTheme(path?: string) {
  if (typeof document === "undefined") return;
  const html = document.documentElement;
  if (path !== undefined) html.classList.toggle("mono", isMonoPath(path));
  html.setAttribute("data-theme", resolve(readChoice()));
}
export function setChoice(choice: ThemeChoice) {
  window.localStorage.setItem(KEY, choice);
  applyTheme();
  window.dispatchEvent(new Event(EVENT));
}

function subscribe(onChange: () => void) {
  const media = window.matchMedia?.("(prefers-color-scheme: dark)");
  const system = () => { applyTheme(); onChange(); };
  window.addEventListener(EVENT, onChange);
  window.addEventListener("storage", system);
  media?.addEventListener("change", system);
  return () => { window.removeEventListener(EVENT, onChange); window.removeEventListener("storage", system); media?.removeEventListener("change", system); };
}
export const useThemeChoice = (): ThemeChoice => useSyncExternalStore(subscribe, readChoice, () => "system");
/** The mode in use now ("light" or "dark"). */
export const useResolvedTheme = (): "light" | "dark" => useSyncExternalStore(subscribe, () => resolve(readChoice()), () => "light");
