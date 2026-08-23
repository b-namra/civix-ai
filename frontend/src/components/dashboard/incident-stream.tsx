"use client";

import { useMemo, useState } from "react";
import { Filter, Search, SlidersHorizontal } from "lucide-react";
import { SeverityBadge, StatusBadge } from "@/components/ui/badges";
import type { Incident, Severity } from "@/types";

function relativeTime(date: string) { const min = Math.max(1, Math.floor((Date.now() - new Date(date).getTime()) / 60_000)); return min < 60 ? `${min}m ago` : `${Math.floor(min / 60)}h ago`; }

export function IncidentStream({ incidents, selectedId, onSelect }: { incidents: Incident[]; selectedId?: string; onSelect: (id: string) => void }) {
  const [query, setQuery] = useState("");
  const [severity, setSeverity] = useState<Severity | "all">("all");
  const filtered = useMemo(() => incidents.filter((item) => (severity === "all" || item.severity === severity) && `${item.title} ${item.locationName} ${item.category}`.toLowerCase().includes(query.toLowerCase())), [incidents, query, severity]);
  return <section className="panel flex min-h-0 flex-col">
    <div className="panel-header"><div><span className="eyebrow">Live operations</span><span className="ml-2 text-[10px] text-slate-600">{filtered.length} active</span></div><button className="text-slate-500" aria-label="Incident filters"><SlidersHorizontal size={14} /></button></div>
    <div className="border-b border-slate-800 p-2.5">
      <label className="flex h-8 items-center gap-2 border border-slate-800 bg-black/30 px-2.5"><Search size={13} className="text-slate-600" /><input value={query} onChange={(e) => setQuery(e.target.value)} className="min-w-0 flex-1 bg-transparent text-[11px] outline-none placeholder:text-slate-700" placeholder="Search live incidents" /></label>
      <div className="mt-2 flex items-center gap-1 overflow-x-auto"><Filter size={11} className="mr-1 shrink-0 text-slate-600" />{(["all", "critical", "high", "moderate"] as const).map((item) => <button key={item} onClick={() => setSeverity(item)} className={`shrink-0 border px-2 py-1 text-[8px] font-bold uppercase tracking-wider ${severity === item ? "border-cyan-500/40 bg-cyan-500/10 text-cyan-200" : "border-slate-800 text-slate-600 hover:text-slate-300"}`}>{item}</button>)}</div>
    </div>
    <div className="min-h-0 flex-1 overflow-y-auto">
      {filtered.map((item) => <button key={item.id} onClick={() => onSelect(item.id)} className={`relative w-full border-b border-slate-800/80 px-3 py-3 text-left transition hover:bg-white/[.025] ${selectedId === item.id ? "bg-cyan-400/[.06]" : ""}`}>
        {selectedId === item.id && <span className="absolute inset-y-0 left-0 w-0.5 bg-cyan-400" />}
        <div className="flex items-center justify-between gap-2"><SeverityBadge severity={item.severity} compact /><span className="text-[9px] tabular-nums text-slate-600">{relativeTime(item.updatedAt)}</span></div>
        <div className="mt-2 font-semibold text-slate-100">{item.title}</div>
        <div className="mt-1 text-[10px] text-slate-500">{item.locationName}</div>
        <div className="mt-2 flex items-center justify-between"><StatusBadge status={item.status} /><span className="text-[9px] text-slate-700">{item.observationCount} obs.</span></div>
      </button>)}
      {!filtered.length && <div className="p-8 text-center text-[11px] text-slate-600">No incidents match the current filters.</div>}
    </div>
  </section>;
}
