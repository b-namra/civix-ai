"use client";

import { PlaceText } from "@/components/ui/place-text";
import { percentText, priorityText } from "@/lib/scores";
import Link from "next/link";
import { useState } from "react";
import { AlertTriangle, ArrowUpRight, ListFilter, Search } from "lucide-react";
import { PageHeader } from "@/components/ui/page-header";
import { SeverityBadge, StatusBadge } from "@/components/ui/badges";
import { useCivixDataset } from "@/hooks/use-civix";

export function IncidentsPage() {
  const { data, isLoading } = useCivixDataset();
  const [query, setQuery] = useState("");
  const incidents = data?.incidents.filter((i) => `${i.title} ${i.locationName} ${i.id}`.toLowerCase().includes(query.toLowerCase())) ?? [];
  return <div className="flex h-full flex-col overflow-hidden"><PageHeader eyebrow="Operations" title="Incident registry" description="Canonical correlated incidents with auditable lifecycle state" icon={AlertTriangle} actions={<span className="text-[10px] uppercase tracking-wider text-slate-500">{incidents.length} records in view</span>} />
    <div className="flex h-12 items-center gap-2 border-b border-slate-800 px-4"><label className="flex h-8 w-80 items-center gap-2 border border-slate-800 bg-black/30 px-2.5"><Search size={13} className="text-slate-600" /><input value={query} onChange={(e) => setQuery(e.target.value)} className="min-w-0 flex-1 bg-transparent text-[11px] outline-none" placeholder="Search incidents, ID or location" /></label><button className="flex h-8 items-center gap-2 border border-slate-800 px-3 text-[10px] uppercase text-slate-500"><ListFilter size={12} />Filters</button></div>
    <div className="min-h-0 flex-1 overflow-auto p-4"><div className="min-w-[900px] border border-slate-800"><div className="grid grid-cols-[130px_1.4fr_1fr_130px_100px_100px_40px] border-b border-slate-800 bg-slate-900/50 px-3 py-2 text-[9px] font-bold uppercase tracking-wider text-slate-600"><span>Priority</span><span>Incident</span><span>Location</span><span>Status</span><span>Confidence</span><span>Updated</span><span /></div>
      {isLoading ? Array.from({ length: 6 }).map((_, i) => <div key={i} className="skeleton h-14 border-b border-slate-800" />) : incidents.map((item) => <Link href={`/staff/incidents/${item.id}`} key={item.id} className="grid grid-cols-[130px_1.4fr_1fr_130px_100px_100px_40px] items-center border-b border-slate-800/80 px-3 py-3 hover:bg-white/[.025]"><SeverityBadge severity={item.severity} compact /><div><div className="font-semibold text-slate-200">{item.title}</div><div className="mt-1 font-mono text-[9px] text-slate-700">{item.id}</div></div><span className="text-[11px] text-slate-500"><PlaceText lat={item.location.latitude} lon={item.location.longitude} line coordinates={false} /></span><StatusBadge status={item.status} /><span className="text-[11px] tabular-nums text-slate-300">{percentText(item.confidence)}</span><time className="text-[10px] text-slate-600">{new Date(item.updatedAt).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</time><ArrowUpRight size={13} className="text-slate-700" /></Link>)}</div></div>
  </div>;
}
