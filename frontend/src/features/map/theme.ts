"use client";

import { useCallback, useEffect, useState } from "react";
import { preferredTheme, type MapTheme } from "./style";

const KEY = "civix.theme";

/** The saved choice, else the phone or computer's light/dark setting. */
export function readTheme(): MapTheme {
  if (typeof window === "undefined") return "light";
  const saved = window.localStorage.getItem(KEY);
  return saved === "dark" || saved === "light" ? saved : preferredTheme();
}

/** One light/dark choice shared by every page. It also sets data-theme on <html> for the CSS. */
export function useTheme(): [MapTheme, (theme: MapTheme) => void] {
  const [theme, setTheme] = useState<MapTheme>(readTheme);
  useEffect(() => { document.documentElement.dataset.theme = theme; }, [theme]);
  const choose = useCallback((next: MapTheme) => {
    try { window.localStorage.setItem(KEY, next); } catch { /* private mode: the choice just isn't remembered */ }
    setTheme(next);
  }, []);
  return [theme, choose];
}

/** Runs before the first paint so the page never flashes the wrong colours. */
export const THEME_BOOT_SCRIPT = `try{var t=localStorage.getItem("${KEY}");if(t!=="dark"&&t!=="light")t=matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light";document.documentElement.dataset.theme=t}catch(e){}`;
