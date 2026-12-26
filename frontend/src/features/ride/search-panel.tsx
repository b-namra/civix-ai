"use client";

import { useEffect, useRef, useState } from "react";
import { ArrowLeft, Building2, Clock3, Crosshair, GraduationCap, Hospital, Landmark, LocateFixed, MapPin, MapPinned, Route as RouteIcon, ShieldAlert, Signpost, X } from "lucide-react";
import type { Place, Stop } from "@/types/places";
import type { Coordinate } from "@/types/routing";
import { formatKm } from "./route-options";
import { GPS_MESSAGES, type GpsFix, type GpsStatus } from "./use-geolocation";
import { usePlaceSearch } from "./use-place-search";

export type Field = "from" | "to";

const ICONS: Record<string, typeof MapPin> = {
  hospital: Hospital, health: Hospital, school: GraduationCap, emergency: ShieldAlert, junction: Signpost,
  road: RouteIcon, landmark: Landmark, area: Building2, place: MapPin,
};

export const placeToStop = (p: Place): Stop => ({ name: p.name, detail: p.secondary_name ? `${p.label} · ${p.secondary_name}` : p.label, lat: p.lat, lon: p.lon, source: "search", placeId: p.id });
export const gpsStop = (fix: GpsFix): Stop => ({ name: "Your location", lat: fix.lat, lon: fix.lon, source: "gps" });

interface SearchPanelProps {
  dark: boolean;
  field: Field;
  from?: Stop;
  to?: Stop;
  near?: Coordinate;
  gps: { fix: GpsFix | null; status: GpsStatus; start: () => void };
  recent: Stop[];
  onField: (field: Field) => void;
  onChoose: (field: Field, stop: Stop) => void;
  onPickOnMap: (field: Field) => void;
  onBack: () => void;
}

/** "Where to?": instant results from our own OpenStreetMap places, recent places, your location, or a pin on the map. */
export function SearchPanel({ dark, field, from, to, near, gps, recent, onField, onChoose, onPickOnMap, onBack }: SearchPanelProps) {
  const [query, setQuery] = useState("");
  const [waitingForGps, setWaitingForGps] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const results = usePlaceSearch(query, near);
  useEffect(() => { input.current?.focus(); }, [field]);

  // "Use my location" may have to wait for the first GPS fix.
  useEffect(() => {
    if (waitingForGps && gps.fix) { onChoose(field, gpsStop(gps.fix)); queueMicrotask(() => setWaitingForGps(false)); }
    if (waitingForGps && (gps.status === "denied" || gps.status === "unavailable" || gps.status === "unsupported")) queueMicrotask(() => setWaitingForGps(false));
  }, [waitingForGps, gps.fix, gps.status, field, onChoose]);

  const useMyLocation = () => {
    if (gps.fix) { onChoose(field, gpsStop(gps.fix)); return; }
    setWaitingForGps(true);
    gps.start();
  };
  const choose = (stop: Stop) => { setQuery(""); onChoose(field, stop); };
  const gpsProblem = gps.status === "denied" || gps.status === "unavailable" || gps.status === "unsupported" ? GPS_MESSAGES[gps.status] : null;

  const box = dark ? "bg-slate-800 text-slate-100 placeholder:text-slate-400" : "bg-slate-100 text-slate-900 placeholder:text-slate-500";
  const row = `flex min-h-14 w-full items-center gap-3 rounded-xl px-2 py-2 text-left ${dark ? "hover:bg-slate-800" : "hover:bg-slate-100"}`;
  const muted = dark ? "text-slate-400" : "text-slate-500";
  const fieldButton = (f: Field, stop: Stop | undefined, placeholder: string) => (
    <button type="button" onClick={() => { setQuery(""); onField(f); }} className={`flex h-11 w-full items-center gap-2 rounded-xl px-3 text-left text-sm ${box} ${field === f ? "ring-2 ring-brand-500" : ""}`}>
      <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${f === "from" ? "bg-brand-500" : "bg-rose-500"}`} />
      <span className={`truncate ${stop ? "" : muted}`}>{stop?.name ?? placeholder}</span>
    </button>
  );

  return <div className="flex flex-col gap-3">
    <div className="flex items-start gap-2">
      <button type="button" onClick={onBack} aria-label="Back to the map" className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full"><ArrowLeft size={22} /></button>
      <div className="flex min-w-0 flex-1 flex-col gap-2">
        {field === "from"
          ? <label className={`flex h-11 items-center gap-2 rounded-xl px-3 ring-2 ring-brand-500 ${box}`}><span className="h-2.5 w-2.5 shrink-0 rounded-full bg-brand-500" /><span className="sr-only">Start</span>
              <input ref={input} value={query} onChange={(e) => setQuery(e.target.value)} placeholder={from?.name ?? "Choose start"} className="h-full min-w-0 flex-1 bg-transparent text-sm outline-none" autoComplete="off" enterKeyHint="search" /></label>
          : fieldButton("from", from, "Choose start")}
        {field === "to"
          ? <label className={`flex h-11 items-center gap-2 rounded-xl px-3 ring-2 ring-brand-500 ${box}`}><span className="h-2.5 w-2.5 shrink-0 rounded-full bg-rose-500" /><span className="sr-only">Destination</span>
              <input ref={input} value={query} onChange={(e) => setQuery(e.target.value)} placeholder={to?.name ?? "Where to?"} className="h-full min-w-0 flex-1 bg-transparent text-sm outline-none" autoComplete="off" enterKeyHint="search" /></label>
          : fieldButton("to", to, "Where to?")}
      </div>
      {query && <button type="button" onClick={() => setQuery("")} aria-label="Clear search" className="mt-1 flex h-9 w-9 items-center justify-center rounded-full"><X size={18} /></button>}
    </div>

    <div className="flex gap-2">
      <button type="button" onClick={useMyLocation} className={`flex h-11 flex-1 items-center justify-center gap-2 rounded-xl text-sm font-semibold ${dark ? "bg-slate-800" : "bg-slate-100"}`}><LocateFixed size={17} />{waitingForGps ? "Finding you…" : "Use my location"}</button>
      <button type="button" onClick={() => onPickOnMap(field)} className={`flex h-11 flex-1 items-center justify-center gap-2 rounded-xl text-sm font-semibold ${dark ? "bg-slate-800" : "bg-slate-100"}`}><Crosshair size={17} />Choose on map</button>
    </div>
    {gpsProblem && <p role="alert" className="rounded-xl bg-amber-100 px-3 py-2 text-xs text-amber-900">{gpsProblem}</p>}

    {query.trim()
      ? <ul aria-label="Search results" className="flex flex-col">
          {results.isError && <li role="alert" className="px-2 py-3 text-sm text-rose-600">Search isn&apos;t working right now: {results.error.message}</li>}
          {results.isFetching && !results.data && <li className={`px-2 py-3 text-sm ${muted}`}>Searching…</li>}
          {results.data?.length === 0 && <li className={`px-2 py-3 text-sm ${muted}`}>Nothing called “{query.trim()}” in the map data. Try another spelling, or choose it on the map.</li>}
          {results.data?.map((p) => {
            const Icon = ICONS[p.kind] ?? MapPin;
            return <li key={p.id}><button type="button" onClick={() => choose(placeToStop(p))} className={row}>
              <span className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-full ${dark ? "bg-slate-800" : "bg-slate-100"}`}><Icon size={18} /></span>
              <span className="min-w-0 flex-1"><span className="block truncate text-sm font-semibold">{p.name}</span><span className={`block truncate text-xs ${muted}`}>{p.label}{p.secondary_name ? ` · ${p.secondary_name}` : ""}</span></span>
              {p.distance_m !== null && <span className={`shrink-0 text-xs ${muted}`}>{formatKm(p.distance_m)}</span>}
            </button></li>;
          })}
        </ul>
      : <section aria-label="Recent places">
          <h2 className={`px-2 pb-1 text-xs font-semibold uppercase tracking-wide ${muted}`}>Recent</h2>
          {recent.length === 0 && <p className={`px-2 py-2 text-sm ${muted}`}>Places you choose show up here. They stay on this device.</p>}
          <ul>{recent.map((s) => <li key={`${s.name}-${s.lat}-${s.lon}`}><button type="button" onClick={() => choose(s)} className={row}>
            <span className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-full ${dark ? "bg-slate-800" : "bg-slate-100"}`}>{s.source === "map" ? <MapPinned size={18} /> : <Clock3 size={18} />}</span>
            <span className="min-w-0 flex-1"><span className="block truncate text-sm font-semibold">{s.name}</span>{s.detail && <span className={`block truncate text-xs ${muted}`}>{s.detail}</span>}</span>
          </button></li>)}</ul>
        </section>}
  </div>;
}
