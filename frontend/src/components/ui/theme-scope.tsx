"use client";

import { useEffect } from "react";
import { usePathname } from "next/navigation";
import { applyTheme } from "@/lib/theme";

/** Keeps the colour mode in step as people move around. */
export function ThemeScope() {
  const path = usePathname();
  useEffect(() => { applyTheme(); }, [path]);
  return null;
}
