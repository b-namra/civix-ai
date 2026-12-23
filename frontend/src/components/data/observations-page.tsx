"use client";

import { useLang } from "@/lib/i18n";
import { lt } from "@/lib/legacy-words";

import { RadioTower } from "lucide-react";
import { CityMap } from "@/components/map/city-map";
import { DataKindBadge } from "@/components/ui/badges";
import { PageHeader } from "@/components/ui/page-header";
import { ProvenancePanel } from "@/components/ui/provenance-panel";
import { useCivixDataset } from "@/hooks/use-civix";
import { useState } from "react";

export function ObservationsPage() { const lang = useLang();
  const { data } = useCivixDataset(); const [selected, setSelected] = useState<string>();
  const observation = data?.observations.find((o) => o.id === selected) ?? data?.observations[0];
  return <div className="legacy flex h-full flex-col"><PageHeader eyebrow={lt(lang, "Evidence layer")} title={lt(lang, "Observations")} description={lt(lang, "Raw and normalized signals retained with source provenance")} icon={RadioTower} /><div className="grid min-h-0 flex-1 gap-2 p-2 xl:grid-cols-[1fr_380px]">
    <section className="panel min-h-0 overflow-auto"><div className="grid min-w-[760px] grid-cols-[110px_1fr_130px_150px_90px_110px] border-b border-slate-800 bg-slate-900/40 px-3 py-2 text-xs uppercase tracking-wider text-slate-600"><span>{lt(lang, "Time")}</span><span>{lt(lang, "Indicator")}</span><span>{lt(lang, "Source")}</span><span>{lt(lang, "Location")}</span><span>{lt(lang, "Confidence")}</span><span>{lt(lang, "State")}</span></div>{data?.observations.map((item) => <button key={item.id} onClick={() => setSelected(item.id)} className={`grid w-full min-w-[760px] grid-cols-[110px_1fr_130px_150px_90px_110px] items-center border-b border-slate-800 px-3 py-3 text-left hover:bg-white/[.025] ${observation?.id === item.id ? "bg-cyan-400/[.05]" : ""}`}><time className="text-xs text-slate-500">{new Date(item.timestamp).toLocaleTimeString()}</time><div><div className="text-xs text-slate-200">{item.indicator}</div><div className="mt-1 font-mono text-xs text-slate-700">{item.id}</div></div><span className="text-xs text-slate-500">{item.source}</span><span className="text-xs text-slate-500">{item.locationName}</span><span className="text-xs text-slate-300">{Math.round(item.confidence * 100)}%</span><DataKindBadge kind="observed" /></button>)}</section>
    <aside className="panel min-h-0 overflow-auto">{observation && <><div className="panel-header"><span className="eyebrow">{lt(lang, "Observation position")}</span><span className="font-mono text-xs text-slate-600">{observation.id}</span></div><CityMap incidents={[]} facilities={[]} className="h-52" /><div className="space-y-4 p-4"><div><div className="eyebrow mb-1">{lt(lang, "Normalized indicator")}</div><div className="text-sm text-slate-200">{observation.indicator}</div><div className="mt-1 text-xs text-slate-600">{observation.type} · {observation.normalized ? "Normalized" : "Raw"}</div></div><div className="grid grid-cols-2 border border-slate-800"><div className="border-r border-slate-800 p-2"><div className="eyebrow">{lt(lang, "Confidence")}</div><div className="mt-1 text-sm">{Math.round(observation.confidence * 100)}%</div></div><div className="p-2"><div className="eyebrow">{lt(lang, "Linked incident")}</div><div className="mt-1 text-xs text-cyan-300">{observation.linkedIncident}</div></div></div><ProvenancePanel provenance={observation.provenance} kind="observed" /></div></>}</aside>
  </div></div>;
}
