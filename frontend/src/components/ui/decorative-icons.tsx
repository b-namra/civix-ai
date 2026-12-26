"use client";

import { useEffect } from "react";

/**
 * Hides icons that only decorate: an icon sitting next to words (a menu item, a heading, a
 * button label, an area name) adds nothing. Icons that stand alone (search, close, locate,
 * zoom, sign out, an icon-only button with an aria-label) are left alone, and so is any icon
 * marked data-keep. "Next to words" uses the text that is actually shown, so a menu icon whose
 * label is hidden on a phone stays visible there.
 */
export function DecorativeIcons() {
  useEffect(() => {
    let frame = 0;
    const sweep = () => {
      frame = 0;
      document.querySelectorAll<SVGElement>("svg.lucide").forEach((icon) => {
        if (icon.closest("[data-keep]")) return;
        const parent = icon.parentElement;
        const words = parent ? (parent.innerText ?? parent.textContent ?? "").trim() : "";
        icon.classList.toggle("icon-deco", words.length > 0);
      });
    };
    const soon = () => { if (!frame) frame = requestAnimationFrame(sweep); };
    sweep();
    const watch = new MutationObserver(soon);
    watch.observe(document.body, { childList: true, subtree: true, characterData: true });
    window.addEventListener("resize", soon);
    return () => { watch.disconnect(); window.removeEventListener("resize", soon); if (frame) cancelAnimationFrame(frame); };
  }, []);
  return null;
}
