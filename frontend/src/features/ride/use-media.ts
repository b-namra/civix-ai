"use client";

import { useSyncExternalStore } from "react";

/** True on screens 768 px and wider, where the bottom sheet becomes a side panel. */
export function useIsDesktop(): boolean {
  return useSyncExternalStore(
    (onChange) => {
      if (typeof window === "undefined" || !window.matchMedia) return () => undefined;
      const query = window.matchMedia("(min-width: 768px)");
      query.addEventListener("change", onChange);
      return () => query.removeEventListener("change", onChange);
    },
    () => (typeof window !== "undefined" && !!window.matchMedia && window.matchMedia("(min-width: 768px)").matches),
    () => false,
  );
}
