"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Search, X } from "lucide-react";
import { searchPlaces } from "@/lib/api/places";
import { REPORT_CATEGORIES } from "@/lib/api/report";
import { isDemoData } from "@/lib/api/client";
import { useT } from "@/lib/i18n";
import type { Incident } from "@/types";

/** Metres between two points (good enough inside one valley). */
export function metres(a: { latitude: number; longitude: number }, b: { latitude: number; longitude: number }): number {
  const k = Math.PI / 180, x = (b.longitude - a.longitude) * k * Math.cos(((a.latitude + b.latitude) / 2) * k), y = (b.latitude - a.latitude) * k;
  return Math.sqrt(x * x + y * y) * 6_371_000;
}

/** Reports whose ID or type matches the words typed (English or Nepali type names). */
export function matchIncidents(incidents: Incident[], query: string): Incident[] {
  const q = query.trim().toLowerCase();
  if (q.length < 2) return [];
  const typeCodes = new Set<string>(REPORT_CATEGORIES.filter((c) => c.en.toLowerCase().includes(q) || c.ne.includes(query.trim())).map((c) => c.api));
  return incidents.filter((i) =>
    (q.length >= 4 && i.id.toLowerCase().includes(q)) ||
    i.category.toLowerCase().replaceAll("_", " ").includes(q) ||
    i.title.toLowerCase().includes(q) ||
    typeCodes.has(i.category));
}

/** Within this distance of a place, a report counts as "at" that place. */
export const NEAR_PLACE_M = 600;

/** Find a report by place, ID or type, and open it. */
export function IncidentSearch({ incidents, onOpen }: { incidents: Incident[]; onOpen: (id: string) => void }) {
  const { t, lang } = useT();
  const [text, setText] = useState("");
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => { const id = setTimeout(() => setQuery(text.trim()), 250); return () => clearTimeout(id); }, [text]);
  useEffect(() => {
    const close = (event: MouseEvent) => { if (box.current && !box.current.contains(event.target as Node)) setOpen(false); };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, []);
  const places = useQuery({
    queryKey: ["staff-search-place", query],
    queryFn: ({ signal }) => searchPlaces(query, { lat: 27.7, lon: 85.324 }, signal),
    enabled: query.length >= 3 && !isDemoData, retry: false, staleTime: 60_000,
  });
  const byWords = useMemo(() => matchIncidents(incidents, query), [incidents, query]);
  const place = places.data?.[0];
  const byPlace = useMemo(() => place ? incidents
    .map((i) => ({ i, d: metres({ latitude: place.lat, longitude: place.lon }, i.location) }))
    .filter(({ d }) => d <= NEAR_PLACE_M).sort((a, b) => a.d - b.d).map(({ i }) => i) : [], [incidents, place]);
  const results = useMemo(() => {
    const seen = new Set<string>();
    return [...byWords.map((i) => ({ i, why: "" })), ...byPlace.map((i) => ({ i, why: t("searchNear", { place: place?.name ?? "" }) }))]
      .filter(({ i }) => (seen.has(i.id) ? false : (seen.add(i.id), true))).slice(0, 8);
  }, [byWords, byPlace, place, t]);
  const typeName = (i: Incident) => REPORT_CATEGORIES.find((c) => c.api === i.category)?.[lang] ?? i.title;
  const choose = (id: string) => { onOpen(id); setOpen(false); setText(""); };

  return <div ref={box} className="municipal-search" role="search">
    <Search aria-hidden />
    <input value={text} placeholder={t("searchPlaceOrIncident")} aria-label={t("searchPlaceOrIncident")} data-testid="incident-search"
      onChange={(e) => { setText(e.target.value); setOpen(true); }} onFocus={() => setOpen(true)}
      onKeyDown={(e) => { if (e.key === "Escape") { setOpen(false); (e.target as HTMLInputElement).blur(); } if (e.key === "Enter" && results[0]) choose(results[0].i.id); }} />
    {text && <button type="button" aria-label="Clear" onClick={() => { setText(""); setQuery(""); }} className="municipal-search-clear"><X size={14} /></button>}
    {open && query.length >= 2 && <ul className="municipal-search-results" role="listbox" data-testid="incident-search-results">
      {results.map(({ i, why }) => <li key={i.id}><button type="button" role="option" aria-selected={false} onClick={() => choose(i.id)}>
        <strong>{typeName(i)}</strong><small>{[why, i.id.slice(0, 8)].filter(Boolean).join(" · ")}</small></button></li>)}
      {results.length === 0 && <li className="empty">{places.isFetching ? t("searchLooking") : t("searchNone")}</li>}
    </ul>}
  </div>;
}
