"use client";

import { useLang } from "@/lib/i18n";
import { lt } from "@/lib/legacy-words";

import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Activity, BarChart3, CloudRain, Database, Droplets, Server, Settings, ShieldAlert, TrafficCone, type LucideIcon } from "lucide-react";
import { DataKindBadge, SeverityBadge } from "@/components/ui/badges";
import { PageHeader } from "@/components/ui/page-header";
import { ProvenancePanel } from "@/components/ui/provenance-panel";
import { useCivixDataset } from "@/hooks/use-civix";
import type { EnvironmentMetric } from "@/types";

const configs: Record<string, { title: string; eyebrow: string; description: string; icon: LucideIcon; color: string }> = {
  weather: { title: "Weather intelligence", eyebrow: "Environment", description: "Persisted normalized observations and forecast guidance", icon: CloudRain, color: "#ababab" },
  hydrology: { title: "Hydrology intelligence", eyebrow: "Water systems", description: "Station readings, river trends and threshold context", icon: Droplets, color: "#4f93df" },
  hazards: { title: "Hazard intelligence", eyebrow: "Risk layer", description: "Active hazard observations and derived exposure indicators", icon: ShieldAlert, color: "#e5aa48" },
  traffic: { title: "Traffic intelligence", eyebrow: "Mobility", description: "Normalized road speeds, disruption and access context", icon: TrafficCone, color: "#ef8354" },
  analytics: { title: "Operational analytics", eyebrow: "Analysis", description: "Cross-domain trends and response performance", icon: BarChart3, color: "#8f7ee7" },
  "data-sources": { title: "Data sources", eyebrow: "Provenance", description: "Provider availability, ingestion state and normalized snapshots", icon: Database, color: "#ababab" },
  "system-health": { title: "System health", eyebrow: "Platform", description: "Core service and persistence health monitoring", icon: Server, color: "#acacac" },
  settings: { title: "Workspace settings", eyebrow: "Configuration", description: "Operational display, data mode and alert preferences", icon: Settings, color: "#82909c" },
};
const series = [{ t: "12:00", v: 24 }, { t: "12:30", v: 29 }, { t: "13:00", v: 26 }, { t: "13:30", v: 42 }, { t: "14:00", v: 56 }, { t: "14:30", v: 71 }, { t: "Now", v: 78 }];

export function IntelligencePage({ kind }: { kind: keyof typeof configs }) { const lang = useLang();
  const { data, isLoading } = useCivixDataset(); const config = configs[kind];
  const metrics = (data?.[kind as keyof typeof data] as EnvironmentMetric[] | undefined) ?? (kind === "analytics" ? data?.hazards : data?.weather) ?? [];
  return <div className="legacy h-full overflow-y-auto"><PageHeader {...config} /><div className="grid gap-3 p-3 lg:grid-cols-[1fr_340px]">
    <div className="space-y-3"><section className="panel"><div className="panel-header"><span className="eyebrow">{lt(lang, "Current operational picture")}</span><span className="flex items-center gap-1 text-xs uppercase text-cyan-300"><Activity size={11} />{lt(lang, "Persisted snapshots")}</span></div><div className="grid gap-px bg-slate-800 sm:grid-cols-2 xl:grid-cols-4">{isLoading ? Array.from({ length: 4 }).map((_, i) => <div key={i} className="skeleton h-28" />) : metrics.map((metric) => <MetricCard key={metric.id} metric={metric} />)}</div></section>
      <section className="panel"><div className="panel-header"><div><span className="eyebrow">{lt(lang, "Six-hour signal trend")}</span><span className="ml-2 text-xs text-slate-700">{lt(lang, "Normalized index")}</span></div><DataKindBadge kind="derived" /></div><div className="h-64 p-4"><ResponsiveContainer width="100%" height="100%"><AreaChart data={series}><defs><linearGradient id={`fill-${kind}`} x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor={config.color} stopOpacity={0.28}/><stop offset="100%" stopColor={config.color} stopOpacity={0}/></linearGradient></defs><CartesianGrid stroke="#202a33" strokeDasharray="2 4" vertical={false}/><XAxis dataKey="t" tick={{ fill: "#687682", fontSize: 9 }} axisLine={{ stroke: "#27323b" }} tickLine={false}/><YAxis tick={{ fill: "#687682", fontSize: 9 }} axisLine={false} tickLine={false}/><Tooltip contentStyle={{ background: "#0d141a", border: "1px solid #2a3741", fontSize: 10 }} /><Area type="monotone" dataKey="v" stroke={config.color} strokeWidth={1.5} fill={`url(#fill-${kind})`} /></AreaChart></ResponsiveContainer></div></section>
      <section className="panel"><div className="panel-header"><span className="eyebrow">{lt(lang, "Operational notes")}</span></div><div className="divide-y divide-slate-800">{["No direct third-party calls are made from this interface.", "Values represent persisted, normalized Civix snapshots.", "Predictions and derived indicators are labeled separately from observations."].map((note, i) => <div key={note} className="flex items-center gap-3 p-3 text-xs text-slate-400"><span className="grid size-5 place-items-center border border-slate-700 text-xs text-slate-600">0{i + 1}</span>{note}</div>)}</div></section>
    </div>
    <aside className="space-y-3"><section className="panel"><div className="panel-header"><span className="eyebrow">{lt(lang, "Intelligence summary")}</span><DataKindBadge kind="ai-summary" /></div><div className="p-4"><p className="border-l-2 pl-3 text-[12px] leading-relaxed text-slate-300" style={{ borderColor: config.color }}>Signals are elevated relative to the recent operating baseline. Teams should monitor linked incidents and verify any predicted impacts against observed field evidence.</p><p className="mt-2 pl-3 text-xs text-slate-600">{lt(lang, "Demo summary · not a verified backend fact")}</p></div></section>{metrics.slice(0, 2).map((metric) => <ProvenancePanel key={metric.id} provenance={metric.provenance} kind={metric.kind} />)}<section className="panel p-3"><div className="eyebrow mb-3">{lt(lang, "Data contract")}</div><div className="space-y-2 text-xs text-slate-500"><div className="flex justify-between"><span>{lt(lang, "Flow")}</span><span className="text-slate-300">{lt(lang, "Frontend → FastAPI → PostGIS")}</span></div><div className="flex justify-between"><span>{lt(lang, "Polling")}</span><span className="text-slate-300">60 seconds</span></div><div className="flex justify-between"><span>{lt(lang, "Fallback")}</span><span className="text-violet-300">{lt(lang, "Typed demo adapter")}</span></div></div></section></aside>
  </div></div>;
}

function MetricCard({ metric }: { metric: EnvironmentMetric }) { const lang = useLang(); return <div className="bg-[#0b1015] p-4"><div className="flex items-start justify-between"><div className="eyebrow">{metric.label}</div><SeverityBadge severity={metric.status} compact /></div><div className="mt-3 text-xl font-semibold tracking-tight text-slate-100">{metric.value}</div><div className="mt-1 text-xs text-slate-600">{metric.trend}</div><div className="mt-3"><DataKindBadge kind={metric.kind} /></div></div>; }
