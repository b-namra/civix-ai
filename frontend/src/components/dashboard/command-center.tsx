"use client";

import { AlertCircle, Activity, CloudRain, Radio, ShieldCheck } from "lucide-react";
import { useWorkspace } from "@/app/providers";
import { IncidentStream } from "@/components/dashboard/incident-stream";
import { IntelligencePanel } from "@/components/dashboard/intelligence-panel";
import { CityMap } from "@/components/map/city-map";
import { FreshnessBadge } from "@/components/ui/badges";
import { useCivixDataset } from "@/hooks/use-civix";

export function CommandCenter({ mapOnly = false }: { mapOnly?: boolean }) {
  const { data, isLoading, isError } = useCivixDataset();
  const { selectedIncidentId, setSelectedIncidentId } = useWorkspace();
  if (isLoading) return <div className="grid h-full grid-rows-[44px_1fr] gap-px bg-slate-800"><div className="skeleton bg-[#0d1217]" /><div className="grid grid-cols-[280px_1fr_320px] gap-px"><div className="skeleton" /><div className="skeleton" /><div className="skeleton" /></div></div>;
  if (isError || !data) return <div className="grid h-full place-items-center"><div className="text-center"><AlertCircle className="mx-auto mb-3 text-red-400" /><h2 className="font-semibold">Operational data unavailable</h2><p className="mt-1 text-xs text-slate-500">Check the API connection or enable demo mode.</p></div></div>;
  const selected = data.incidents.find((item) => item.id === selectedIncidentId);
  const high = data.incidents.filter((item) => item.severity === "critical" || item.severity === "high").length;
  if (mapOnly) return <div className="h-full p-2"><CityMap incidents={data.incidents} facilities={data.facilities} className="h-full border border-slate-800" />{selected && <div className="absolute right-3 top-[60px] z-30 h-[calc(100%-76px)] w-[340px]"><IntelligencePanel dataset={data} selected={selected} /></div>}</div>;
  return <div className="grid h-full grid-rows-[44px_minmax(0,1fr)_34px] bg-[#070a0d]">
    <div className="flex items-center gap-4 overflow-x-auto border-b border-slate-800 bg-[#0b1014] px-3">
      <div className="mr-1 flex items-center gap-2 border-r border-slate-800 pr-4"><span className="size-2 bg-amber-400" /><span className="text-[10px] font-black tracking-[.13em]">KATHMANDU VALLEY</span></div>
      <div className="flex items-center gap-2 text-[10px] uppercase"><span className="text-slate-600">Operational status</span><strong className="text-amber-300">Elevated</strong></div>
      <Metric label="Active incidents" value={data.incidents.length} critical />
      <Metric label="High priority" value={high} />
      <Metric label="Observations / 24h" value={124} />
      <div className="ml-auto"><FreshnessBadge state="live" label="Data 47 sec" /></div>
      {data.demo && <span className="border border-violet-500/30 bg-violet-500/10 px-2 py-1 text-[8px] font-bold uppercase tracking-wider text-violet-300">Demo scenario</span>}
    </div>
    <div className="grid min-h-0 gap-1.5 p-1.5 md:grid-cols-[250px_minmax(360px,1fr)] xl:grid-cols-[270px_minmax(480px,1fr)_320px]">
      <IncidentStream incidents={data.incidents} selectedId={selectedIncidentId} onSelect={setSelectedIncidentId} />
      <CityMap incidents={data.incidents} facilities={data.facilities} className="min-h-[380px] border border-slate-800" />
      <div className="hidden min-h-0 xl:block"><IntelligencePanel dataset={data} selected={selected} /></div>
    </div>
    <div className="flex items-center gap-5 overflow-hidden border-t border-slate-800 bg-[#090e12] px-3 text-[9px] uppercase tracking-wider text-slate-600">
      <span className="flex items-center gap-1.5 text-cyan-300"><Radio size={10} />Operational feed</span><Feed icon={CloudRain} text="Heavy precipitation · southern valley" time="14:38" /><Feed icon={Activity} text="Bagmati station rising" time="14:36" /><Feed icon={ShieldCheck} text="All core data services responding" time="14:35" />
    </div>
  </div>;
}

function Metric({ label, value, critical }: { label: string; value: number; critical?: boolean }) { return <div className="flex items-baseline gap-1.5 whitespace-nowrap"><strong className={`text-sm tabular-nums ${critical ? "text-red-300" : "text-slate-200"}`}>{value}</strong><span className="text-[9px] uppercase tracking-wider text-slate-600">{label}</span></div>; }
function Feed({ icon: Icon, text, time }: { icon: typeof Activity; text: string; time: string }) { return <span className="hidden items-center gap-1.5 whitespace-nowrap lg:flex"><Icon size={10} />{text}<time className="text-slate-700">{time}</time></span>; }
