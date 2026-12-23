"use client";

import { useWhere } from "@/hooks/use-where";
import { useT } from "@/lib/i18n";
import { coordinateText, whereLine, whereText } from "@/lib/where";

/** A place in words, with the coordinates as small secondary text. */
export function PlaceText({ lat, lon, fallback, line = false, coordinates = true }: { lat: number; lon: number; fallback?: string; line?: boolean; coordinates?: boolean }) {
  const { lang, t } = useT();
  const where = useWhere(lat, lon);
  const text = whereText(where.data, lang);
  const main = line ? whereLine(where.data, lang) : text?.main;
  return <span className="min-w-0">
    <span>{main ?? fallback ?? (where.isPending && where.fetchStatus !== "idle" ? "…" : t("placeNoName"))}</span>
    {!line && text?.area ? <span className="block text-xs text-ink-muted">{text.area}</span> : null}
    {coordinates && <span className="block text-[11px] text-ink-muted tabular-nums">{coordinateText(lat, lon)}</span>}
  </span>;
}
