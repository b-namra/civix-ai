"use client";

import { useEffect } from "react";
import { usePathname } from "next/navigation";
import { applyTheme } from "@/lib/theme";

/** Keeps the colour mode, and which screens use the new colours, in step as people move around. */
export function ThemeScope() {
  const path = usePathname();
  useEffect(() => { applyTheme(path ?? "/"); }, [path]);
  return null;
}
