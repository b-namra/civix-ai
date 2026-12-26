"use client";

import { useLang } from "@/lib/i18n";
import { lt } from "@/lib/legacy-words";

import { useState } from "react";
import { Building2, MapPin, Route } from "lucide-react";
import { CityMap } from "@/components/map/city-map";
import { PageHeader } from "@/components/ui/page-header";
import { ProvenancePanel } from "@/components/ui/provenance-panel";
import { useCivixDataset } from "@/hooks/use-civix";

export function InfrastructurePage() { const lang = useLang();
  const { data } = useCivixDataset(); const [type, setType] = useState("all"); const [selected, setSelected] = useState<string>();
  const facilities = data?.facilities.filter((f) => type === "all" || f.type === type) ?? []; const current = facilities.find((f) => f.id === selected) ?? facilities[0];
  return <div className="legacy flex h-full flex-col"><PageHeader eyebrow={lt(lang, "GIS assets")} title={lt(lang, "Critical infrastructure")} description={lt(lang, "Persisted facilities, road access and nearby operational context")} icon={Building2} /><div className="flex h-11 items-center gap-1 overflow-x-auto border-b border-slate-800 px-3">{["all", "hospital", "police", "fire", "bridge", "evacuation"].map((item) => <button key={item} onClick={() => setType(item)} className={`border px-2.5 py-1.5 text-[9px] font-bold uppercase tracking-wider ${type === item ? "border-cyan-500/40 bg-cyan-500/10 text-cyan-200" : "border-slate-800 text-slate-600"}`}>{item}</button>)}</div><div className="grid min-h-0 flex-1 grid-cols-1 gap-2 p-2 md:grid-cols-[300px_1fr]"><section className="panel min-h-0 overflow-y-auto">{facilities.map((facility) => <button key={facility.id} onClick={() => setSelected(facility.id)} className={`w-full border-b border-slate-800 p-3 text-left hover:bg-white/[.025] ${current?.id === facility.id ? "bg-cyan-400/[.05]" : ""}`}><div className="flex justify-between"><span className="font-semibold text-slate-200">{facility.name}</span><span className={`text-[9px] uppercase ${facility.status === "operational" ? "text-emerald-300" : "text-amber-300"}`}>{facility.status}</span></div><div className="mt-1 flex items-center gap-1 text-[10px] text-slate-600"><MapPin size={10} />{facility.locationName}</div><div className="mt-2 text-[9px] uppercase tracking-wider text-slate-700">{facility.type}</div></button>)}</section><section className="panel relative min-h-0"><CityMap incidents={data?.incidents ?? []} facilities={facilities} className="h-full" showFacilities />{current && <div className="absolute bottom-3 left-3 z-20 w-72 border border-slate-700 bg-[#0a1117]/95 p-3 shadow-2xl backdrop-blur"><div className="flex justify-between"><div><div className="eyebrow">{lt(lang, "Selected facility")}</div><div className="mt-1 font-semibold text-slate-100">{current.name}</div></div><Building2 size={17} className="text-cyan-300" /></div><div className="mt-3 flex items-center gap-2 border-y border-slate-800 py-2 text-[10px] text-slate-400"><Route size={12} />{current.access}</div><div className="mt-3"><ProvenancePanel provenance={current.provenance} kind="observed" /></div></div>}</section></div></div>;
}
