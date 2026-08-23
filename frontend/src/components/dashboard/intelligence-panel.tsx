"use client";

import Link from "next/link";
import { BrainCircuit, Building2, Clipboard, Crosshair, Droplets, ExternalLink, MapPin, Thermometer, Wind, X } from "lucide-react";
import { useWorkspace } from "@/app/providers";
import { DataKindBadge, SeverityBadge, StatusBadge } from "@/components/ui/badges";
import { ProvenancePanel } from "@/components/ui/provenance-panel";
import type { CivixDataset, Incident } from "@/types";

function IncidentIntelligence({ incident }: { incident: Incident }) {
  const { setSelectedIncidentId } = useWorkspace();
  return <div className="flex min-h-0 flex-1 flex-col">
    <div className="flex items-start justify-between border-b border-slate-800 p-4"><div><div className="mb-2 flex gap-2"><SeverityBadge severity={incident.severity} /><StatusBadge status={incident.status} /></div><h2 className="text-base font-semibold text-slate-100">{incident.title}</h2><p className="mt-1 flex items-center gap-1 text-[11px] text-slate-500"><MapPin size={11} />{incident.locationName}</p></div><button onClick={() => setSelectedIncidentId(undefined)} className="text-slate-600 hover:text-slate-200" aria-label="Close intelligence drawer"><X size={16} /></button></div>
    <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-4">
      <section><div className="mb-2 flex items-center justify-between"><span className="eyebrow">Situation</span><DataKindBadge kind="ai-summary" /></div><p className="border-l-2 border-cyan-500/50 pl-3 text-[12px] leading-relaxed text-slate-300">{incident.summary}</p><p className="mt-1 pl-3 text-[9px] text-slate-600">Operational summary · verify against observed sources</p></section>
      <section><div className="eyebrow mb-2">Assessment</div><div className="grid grid-cols-3 border border-slate-800 bg-black/20">{[["Confidence", `${Math.round(incident.confidence * 100)}%`], ["Observations", incident.observationCount], ["Priority", `${Math.round(incident.priorityScore * 100)}`]].map(([label, value]) => <div key={label} className="border-r border-slate-800 p-2 last:border-0"><div className="text-[9px] uppercase text-slate-600">{label}</div><div className="mt-1 text-sm font-semibold tabular-nums text-slate-200">{value}</div></div>)}</div></section>
      <section><div className="eyebrow mb-2">Risk indicators</div><div className="space-y-1.5">{incident.riskFactors.map((factor, i) => <div key={factor} className="flex items-center justify-between border border-slate-800 px-2.5 py-2 text-[11px] text-slate-300"><span>{factor}</span><span className={i === 0 ? "text-red-300" : "text-amber-300"}>{i === 0 ? "ELEVATED" : "ACTIVE"}</span></div>)}</div></section>
      <section><div className="eyebrow mb-2">Nearby infrastructure</div>{incident.nearbyFacilities.map((facility) => <div key={facility} className="flex items-center gap-2 border-b border-slate-800 py-2 text-[11px] text-slate-400"><Building2 size={13} className="text-cyan-500" />{facility}</div>)}</section>
      <ProvenancePanel provenance={incident.provenance} kind="derived" />
    </div>
    <div className="grid grid-cols-2 gap-2 border-t border-slate-800 p-3"><button onClick={() => navigator.clipboard?.writeText(`${incident.location.latitude}, ${incident.location.longitude}`)} className="flex h-8 items-center justify-center gap-2 border border-slate-700 text-[9px] font-bold uppercase tracking-wider text-slate-400 hover:text-white"><Clipboard size={12} />Copy coordinates</button><Link href={`/incidents/${incident.id}`} className="flex h-8 items-center justify-center gap-2 bg-cyan-500/15 text-[9px] font-bold uppercase tracking-wider text-cyan-200 hover:bg-cyan-500/25">Full incident <ExternalLink size={11} /></Link></div>
  </div>;
}

export function IntelligencePanel({ dataset, selected }: { dataset: CivixDataset; selected?: Incident }) {
  if (selected) return <section className="panel flex min-h-0 flex-col"><IncidentIntelligence incident={selected} /></section>;
  const weather = dataset.weather;
  return <section className="panel flex min-h-0 flex-col">
    <div className="panel-header"><span className="eyebrow">Area intelligence</span><span className="flex items-center gap-1 text-[9px] uppercase text-cyan-300"><Crosshair size={11} />Map extent</span></div>
    <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-4">
      <section><div className="mb-2 flex items-center justify-between"><span className="eyebrow">Situation</span><DataKindBadge kind="ai-summary" /></div><div className="border-l-2 border-amber-400/60 pl-3"><p className="text-[12px] leading-relaxed text-slate-300">Heavy rainfall combined with elevated Bagmati water levels has increased localized flood risk across southern Kathmandu.</p><p className="mt-2 text-[9px] text-slate-600">Generated from persisted operational signals · not a verified fact</p></div></section>
      <section><div className="eyebrow mb-2">Environmental conditions</div><div className="grid grid-cols-2 gap-px border border-slate-800 bg-slate-800">{weather.slice(0, 4).map((metric, i) => { const Icon = [Droplets, Thermometer, Wind, BrainCircuit][i]; return <div key={metric.id} className="bg-[#0b1015] p-3"><Icon size={13} className="mb-2 text-cyan-400" /><div className="text-[9px] uppercase text-slate-600">{metric.label}</div><div className="mt-1 font-semibold text-slate-200">{metric.value}</div><div className="mt-1 text-[9px] text-slate-600">{metric.trend}</div></div>; })}</div></section>
      <section><div className="eyebrow mb-2">Operational risk</div>{[["Flood exposure", "HIGH", "w-[82%]", "bg-red-400"], ["Road disruption", "ELEVATED", "w-[64%]", "bg-amber-400"], ["Facility access", "WATCH", "w-[38%]", "bg-cyan-400"]].map(([label, value, width, color]) => <div key={label} className="mb-3"><div className="mb-1 flex justify-between text-[10px]"><span className="text-slate-500">{label}</span><span className="font-bold text-slate-300">{value}</span></div><div className="h-1 bg-slate-800"><div className={`h-full ${width} ${color}`} /></div></div>)}</section>
      <ProvenancePanel provenance={weather[0].provenance} kind="observed" />
    </div>
  </section>;
}
